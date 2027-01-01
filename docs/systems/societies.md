# Societies System

Social structures, organizations, reputation, and legend tracking for character identities (personas).

**Source:** `src/world/societies/`

---

## Enums (types.py)

```python
from world.societies.types import ReputationTier
# Values: REVILED, DESPISED, DISLIKED, DISFAVORED, UNKNOWN, FAVORED, LIKED, HONORED, REVERED

# Convert numeric reputation to tier
tier = ReputationTier.from_value(350)       # ReputationTier.LIKED
tier.display_name                            # "Liked"
tier.range_description                       # "+250 to +499"
```

**Reputation Tier Thresholds:**

| Tier | Range |
|------|-------|
| Reviled | -1000 to -750 |
| Despised | -749 to -500 |
| Disliked | -499 to -250 |
| Disfavored | -249 to -100 |
| Unknown | -99 to +99 |
| Favored | +100 to +249 |
| Liked | +250 to +499 |
| Honored | +500 to +749 |
| Revered | +750 to +1000 |

---

## Models

### Core Structures (SharedMemoryModel - cached)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `Society` | Socio-political stratum within a Realm | `name`, `realm` (FK to `realms.Realm`), `description`, 6 principle fields (`mercy`, `method`, `status`, `change`, `allegiance`, `power`) |
| `OrganizationType` | Template with default rank titles for org categories | `name`, `reach` (`EnemyReach`, #3621: how far a group of this type reaches a character who made an enemy of it; prices the enemy on the group scale), `rank_1_title` through `rank_5_title` |
| `Organization` | Specific group within a Society | `name`, `society`, `org_type`, `is_covert` (#2820, #4570: clandestine; a checkbox on the organization, not its type, since a 'tradition' type holds an open academy and a secret lodge alike; hidden from public listings, joining mints a Secret), `admits_player_characters` (#4852: a player character may join from creation; the organization is listed at Final Touches for a card that opens a membership, `character_creation.offers.organization_choices`), `family`, 6 `*_override` principle fields, 5 `rank_*_title_override` fields, `patron` (#5110, ADR-5110: nullable FK → `worship.WorshippedBeing`, SET_NULL, the god this org stands behind, shown by the god's own name. A house's is written once, at founding, from the god picked on its charter's patron question (`houses.creator._stamp_facets`); staff change it with `almanach_edit_house`'s `patron_being_id` or in admin; read by the house block's `patron`, the Almanach document and the god's sworn-houses list) |

### Membership and Reputation (SharedMemoryModel - per-persona instances)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `OrganizationRank` | One rung on an org's five-tier authority ladder | `organization`, `name`, `tier` (1 highest, 5 lowest), `can_invite`, `can_kick`, `can_manage_ranks`, `can_lead_rituals`, `can_declare_standing` (#3290), `can_resolve_appeals` (#3293) |
| `OrganizationMembership` | Links a Persona to an Organization at a rank; every creation path applies the organization's `OrganizationCodexGrant` rows to the new member (#3788) | `organization`, `persona` (FK to `scenes.Persona`), `rank` (FK to `OrganizationRank`), `joined_date`, `left_at`, `exiled_at`, `favor` (`MembershipFavor`: in favour / in disgrace / exiled, the organization's verdict on a member who is still a member, #4106; distinct from `exiled_at`, which removes them) + `favor_note` |
| `OrganizationMembershipOffer` | Pending or resolved invitation/application | `organization`, `from_persona`, `to_persona`, `kind` (`INVITE`/`APPLICATION`), `status` (`PENDING`/`ACCEPTED`/`DECLINED`/`CANCELLED`), `created_at`, `resolved_at` |
| `SocietyReputation` | Persona's reputation with a Society | `persona`, `society`, `value` (-1000 to +1000) |
| `OrganizationReputation` | Persona's reputation with an Organization | `persona`, `organization`, `value` (-1000 to +1000) |
| `DistinctionPrestigeGrant` (#4852, slice 6 of #4813) | A card's starting prestige, paid once at finalize through `renown.apply_starting_prestige` (the `award_deed_prestige` seam; negative valid, no Legend row); the Final Touches story becomes the pick's `CharacterDistinction.notes` | `distinction` (O2O `Distinction`, `related_name="prestige_grant"`), `amount` (non-zero) |
| `DistinctionOrganizationGrant` (#4852) | The membership a card opens, seated once at finalize through `join_organization`: the grant's organization, or the player's pick from the realm's admitting organizations at Final Touches | `distinction` (O2O, `related_name="organization_grant"`), `organization` (nullable FK, PROTECT; null = the player picks), `rank` (nullable FK `OrganizationRank`, PROTECT, that organization's; null = the entry rank) |
| `DistinctionOrganizationTie` (#4856) | The tie a card opens at Final Touches, free: a membership at the entry rank or starting renown at `types.FAVORED_FLOOR` with one of the realm's admitting organizations of `org_type`, the player's pick (`character_creation.offers.organization_choices(draft, org_type=...)`) | `distinction` (O2O, `related_name="organization_tie"`), `org_type` (nullable FK `OrganizationType`, PROTECT; null = any) |
| `StandingDeclaration` (#3290) | A leader's audited favor/disfavor declaration | `organization`, `target_persona`, `declared_by_persona`, `direction` (`StandingDirection` FAVOR/DISFAVOR), `delta_applied`, `citation`, `game_week` (FK, rate-limit key), `created_at`; unique per (organization, target_persona, game_week) |

### Legend System (models.Model)

**Settled, not asserted (#3463, ADR-0249; priced by #4599, ADR-4599).** Legend is priced
at the END of a story unit by `world.societies.legend_settlement.settle_legend_for`, the
single mint seam. Stories, battles, the `LEGEND_AWARD` effect, standoffs, missions, renown
awards and the Audere crossing each build one `LegendClaim` (their own world adapted into
system-agnostic inputs, ADR-0010) and the seam prices it. Per participant:

> value = danger x worth x stage x fight size

1. **Danger.** The participant's OWN effective risk (ADR-0077), priced against their own
   level, pays `RiskCalibration.legend_award` (fallback `RISK_LEGEND_AWARDS`: None 0, Low
   10, Moderate 50, High 250, Extreme 1500). There is no floor: None pays nothing, any real
   chance of death pays something, and each step down at least halves the value. Safe play
   cannot advance anyone.
2. **Worth.** The sum over held stakes of scope size x severity size x held share. A stake
   lost adds nothing; a source with no stakes counts as 100%. `ImpactTier` has six scope
   steps (Personal, Local, City, Regional, Nation, World). Personal covers the characters and
   their families: heroism starts when strangers are at risk (ADR-4599-B).
3. **Stage.** A beat pays a share (10%) scaled by its **fight size** (skirmish 50, fight 100,
   major 150, battle 200); the **story end** pays 100% once per table run (per progress
   record), summing every staked beat that table completed; a **mission end** and an Audere
   **crossing** pay 100% once.
4. **Notable foe.** A boss-tier or hero-killer foe at or above the party's average level
   pays every participant danger x foe size (survived 4, wounded 8, defeated 16), once per
   foe, never per blow or killing blow.
5. **Station.** `min(earner level, threat level)`, stamped as `LegendEntry.earned_at_level`,
   never folded into `base_value`.
6. **Standout pass.** Brilliance on a crucial contribution pays a solo deed even when the unit
   was lost (ADR-0122, generalized past `Battle`).

Every size is a percent in the staff-editable `LegendSize` table (one row per
`LegendSizeKey`); `LEGEND_SIZE_DEFAULTS` holds the placeholder defaults a missing row falls
back to. An **outcome degree** (standard 100, good 125, great 175, legendary 250) scales a
`LEGEND_AWARD` effect's roll. Authored amounts (`RenownAwardConfig.risk`, a mission line's
amount, an effect's `legend_base_value`, a standoff tier's `legend_value`) are **ceilings**,
never payouts. #676's three independent scales are preserved: a royal wedding stays high
Magnitude, NONE Risk: famous, not legendary. The owned-outputs registry
(#5510, once it lands) is the mechanical check that no Legend writer lives outside the
seam; until then a few writers of zero or gated value remain beside it (door, feeding,
ceremony and inventory deeds at 0, and the crafting reward hook). Spreading a tale is unchanged.

An encounter's risk level reads on the same danger ladder (Lethal is Extreme) and a GM who is
not staff may not set one above `GMLevelCap.max_beat_risk`, on telnet and the web alike; the
declared danger, the telnet `story mark` and the encounter risk all ask
`world.gm.services.danger_problem`.

A beat that never locked a contract pays nothing unless its GM declared danger afterwards
when marking it (`BeatCompletion.danger_declared_after`, never above their
`GMLevelCap.max_beat_risk`), which pays at Personal scope. A contract locks at the higher of
the beat's own risk and the worst danger on its failure cascade (a later
beat counts at its risk, a fight linked to a later beat at its risk level; a reachable
removal is the readiness gate, not a grade). A GM's
`GMLevelCap.max_impact_tier` caps the scope of any story or stake they write, and
`MissionTemplate.scope` sizes a mission. "Scope" means size everywhere: `Story.scope`,
`Stake.scope` and `MissionTemplate.scope` share the `ImpactTier` ladder, and a stake's
scope may not exceed its story's scope. Who a story belongs to is `Story.owner`.

**The contribution ledger.** While a stakes contract is open on the running beat, each check
resolved through `perform_check` writes a `LegendContribution` row
(`checks.services._record_legend_contribution`), which settlement reads for the standout pass.
Its `success_level` is server-only and is never serialized to another player.

Authored tuning: `LegendSize`, `RiskCalibration.legend_award`, `RenownMagnitudeAward`,
`LegendSettlementConfig` (standout dials). Python constants are fallbacks only.

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `LegendSize` (#4599) | One staff-editable size percent of the Legend price | `key` (unique, `LegendSizeKey`), `percent` |
| `LegendEntry` | A deed that earns legend for a persona | `persona`, `title`, `description`, `base_value`, `original_base_value` (value at minting; the honor cap measures from it), `source_note`, `location_note`, `societies_aware` (M2M) |
| `LegendSpread` | An instance of spreading/embellishing a deed | `legend_entry`, `spreader_persona`, `value_added`, `description`, `method`, `societies_reached` (M2M) |
| `LegendLevelCalibration` (#3466) | Per-level dials for honoring and deed-granted titles | `level` (unique), `honor_hares_required`, `honor_value_added`, `deed_title_threshold`. Authored content; unguarded lookups (a missing row raises, surfacing on the admin required-content panel rather than silently mispricing an honor). The default-rows button makes one row for each level from 0 to 30, and the rite itself (#5662). `honors.rite_of_honors()` finds the rite by the function it runs, so staff may name it as they like |
| `LegendHonor` (#3466) | One paid, written testimony to a deed | `deed`, `honorer` (PROTECT — story-significant), `journal_entry`, `deed_story`, `hares` (M2M to Golden Hares spent), `hares_spent`, `value_added`, `established_deed`; unique per (deed, honorer) |

**Spreading a deed grows fame *and* prestige.** On a successful `spread_a_tale`
retelling (`_resolve_spread_tale`), besides adding traffic-scaled legend, the deed
subject's **fame** (`apply_spread_fame_bump` — fast, larger, and it decays) and
**prestige** (`apply_spread_prestige_bump` — slow, smaller, permanent
`prestige_from_deeds`; #2168) both grow, each scaled by the room's
`room_activity_band` multiplier. A Social Hub (#1694) boosts that multiplier via
room traffic, so it amplifies both. Fame tier separately acts as a display
multiplier on prestige.

#### The Rite of Honors (#3466, ADR-0253; cap by ADR-4599)

A character spends Golden Hares and writes a public journal to honor another
character's deed — raising a witnessed deed's `base_value`, or *establishing* a
fresh solo deed for an extraordinary act the automatic settlement never
credited. `world.societies.honors.honor_deed` is the single seam, dispatched by
the "Rite of Honors" `magic.Ritual` row (`SERVICE` execution kind,
`hedge_accessible=False` — a Gifted rite by ruling). It works posthumously by
design: nothing in `honors.py` checks life-state, and nothing should.

**The cap rule (ADR-4599, superseding ADR-0252).** Honoring may raise a deed's `base_value`
only up to double its `original_base_value`, written once when the deed was minted:
`headroom = 2 x original - base_value`, and a headroom of zero refuses
(`DeedAtCeilingError`). One honor always lands on a deed below its cap, and no number of
honors passes double. A deed an honor establishes takes its event's value as its original.
The rite refuses any character one account plays, as well as the honorer's own
(`CannotHonorOwnAccountError`). `legend_settlement.raise_deed_by_honor` is the one writer.
Several refinements close gaps that the cap alone doesn't:
- **Establishing refuses when the honoree already has an active deed anchored to
  that event** (`HonoreeAlreadyAnchoredError`) — otherwise several honorers could
  each establish a separate full-ceiling deed for the same act, uncapping the
  aggregate the ceiling exists to bound. Many voices are meant to grow ONE deed.
  The anchoring `LegendEvent` row is locked (`select_for_update()`) before this
  check runs, so two concurrent establishes against the same event serialize
  behind one commit rather than both reading "no anchored deed yet" (the
  amplify branch gets the equivalent guarantee for free via the deed's own row
  lock).
- **Establishing also requires the HONOREE to have witnessed the anchoring
  event**, not just the honorer — checked against the same
  `scene_witness_personas` list the honorer is checked against
  (`HonoreeNotPresentToEstablishError`). Gating only the honorer would let a
  witness mint a full-ceiling deed for someone who was never at the event,
  inventing peril they never faced. This is deliberately a presence check, not
  a widened `HonoreeAlreadyAnchoredError` scoped across a sheet's personas —
  that would become a mask-identity oracle (telling a prober that some other
  persona on the same sheet already has a deed there).
- **A struck deed (`LegendEntry.is_active=False`) proves nothing.** It doesn't
  count toward the station used when establishing a sibling deed, doesn't block
  a fresh deed from being established under the same event, and amplifying one
  is refused outright (`DeedNotActiveError`) — it is worth nothing everywhere
  else a deed's value is read, so a paid rite could never raise a number any
  read path will ever surface.

**Titles retarget to Persona (ADR-0253).** `achievements.PersonaTitle`
(`maybe_grant_deed_title`, called from `honor_deed`'s last step) mints a title
when a deed crosses its station's `LegendLevelCalibration.deed_title_threshold`,
landing on `deed.persona` — the face that did it, never the character sheet.
Titles hang on **Persona** throughout precisely because Legend is persona-scoped
throughout; a deed earned behind a mask titles the mask and can never surface on
the character sheet to out the player. Achievement-sourced titles (the
unrelated `RewardDefinition` TITLE path) resolve to the sheet's **PRIMARY**
persona, never the active one — an achievement is a fact about who the
character *is*, not whatever disguise happened to be worn when a stat ticked
over.

**The honorer is always the PRIMARY persona, never whatever face is active.**
`honor_deed` resolves `honorer_persona = character_sheet.primary_persona`
unconditionally — the same argument `_grant_title` makes for achievement
titles. An honor is a named public act: the journal is authored by
`character_sheet` (the real character) and the mirrored scene pose
(`_post_declaration`) always posts under the primary persona regardless of
what's active, so recording a mask as `LegendHonor.honorer` would be a
deterministic mask-to-real link sitting right beside that public journal. The
rite is always performed as yourself.

**Eligibility, in order** (`honor_deed`'s Step 2, all before any write):
amplifying requires already knowing the deed (`knows_deed`), not having
already honored it (`unique_honor_per_honorer`), and the deed being active
(struck deeds refuse amplification outright); establishing requires having
witnessed the anchoring event's scene (both the honorer AND the honoree,
above) and not being the honoree's own face. Both refuse honoring your own
deed. Pricing (`LegendLevelCalibration`, keyed by the honorer's own level) and
affordability (Golden Hares via `resolve_unredeemed_favor_tokens`) run only
after eligibility clears.

### Obligations (#2428)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `OrganizationObligation` | A personal debt of one Golden Hare owed by a character to an org (e.g. an Unbound Prospect's unpaid Academy entrance) | `debtor` (FK to `character_sheets.CharacterSheet`, CASCADE, `related_name="org_obligations"`), `creditor` (FK to `Organization`, PROTECT, `related_name="personal_obligations_owed"` — **not** `obligations_owed`, which `currency.OrgObligation.from_organization` already claims for its unrelated org-to-org tithe/tax concept), `origin` (`ObligationOrigin`: `ACADEMY_ENTRANCE`/`OTHER`), `state` (`ObligationState`: `OWED`/`SETTLED`/`SETTLED_BY_SPONSOR`), `created_at`, `settled_at`, `settled_by_token` (FK to `currency.FavorTokenDetails`, SET_NULL, string ref) |

Rows are never deleted — a settled obligation is permanent history, not a
cleared flag. `obligation_services.py`:

- `settle_obligation(obligation, token)` — redeems `token` via
  `currency.redeem_favor_token(token, redeemer_org=obligation.creditor)` (Task
  1's typed surface: raises `ValidationError` if the token is already redeemed
  or not issued by the creditor), then flips `OWED` → `SETTLED` and stamps
  `settled_at`/`settled_by_token`. Raises `ObligationNotOwedError` if the
  obligation isn't `OWED`. Live caller: `world.npc_services.effects.
  run_settle_obligation_offer` (the `OfferKind.SETTLE_OBLIGATION` effect handler),
  reached via the Academy Registrar's ungated offer
  (`world.npc_services.seeds.ensure_academy_registrar_role`) — the whole-branch-fix
  front door that lets a debtor actually pay this off in play.
- `has_open_obligation(sheet, org)` — read-only gate: `True` iff `sheet` has
  an `OWED` row against `org`. Consumed by the Academy training gate (#2440).

**CG-finalize hook (#2428 Task 3):** `world.character_creation.services.finalize_magic_data`
resolves the "Shroudwatch Academy" `Organization` by name (seeded by
`world.seeds.character_creation.ensure_shroudwatch_academy`, `tradition=None` —
deliberate NULL, #2426 ruling) and creates one `ACADEMY_ENTRANCE` obligation row
per character: `OWED` when `draft.selected_tradition.name == "Unbound"`, else
`SETTLED_BY_SPONSOR` with `settled_at` stamped and `settled_by_token` left `NULL`
(the sponsor's Hare is lore-recorded, not a minted item at CG time). Defensive
logged skip (no row created) if the Academy isn't seeded yet, mirroring
`seed_beginning_traditions`'s Unbound-tradition skip. `get_or_create`-idempotent.

FK direction (ADR-0010): societies is the dependent side of this edge (an
obligation is a societies concept that happens to be settled with a currency
instrument), so `settled_by_token` uses the string ref
`"currency.FavorTokenDetails"` and `obligation_services.py` deferred-imports
`world.currency.services` at call time rather than at module load.

**A deed belongs to the face that did it (#5403).** Crossing, combat aftermath, dramatic
moment, mission and ceremony-officiant deeds, and the fame from a mission report, go to the
worn face (a mission accepted under a persona keeps that persona; a tale is told by the face
that earned each deed). The honor rite, achievement titles and prestige, and an honoree a
ceremony names by sheet stay on the primary persona.

**Audere Majora crossing → deed.** When a character completes an Audere Majora
threshold crossing (`world/magic/audere_majora.py`), `_mint_crossing_deed` calls
`fire_renown_award` using the threshold's authored `RenownAwardConfig` fields
(magnitude/risk/reach/archetypes). This creates a `LegendEntry` attributed to the
face worn at the crossing (and fires fame/prestige awards; society reputation only for
a primary or established face). The
resulting entry is linked back via `AudereMajoraCrossing.legend_entry` (OneToOneField,
related_name `audere_majora_crossing`). Personas present in the scene are recorded as
`WITNESSED` via `grant_deed_knowledge`. No `LegendEntry` is created when
`threshold.risk == NONE`.

---

## Appeals to organizations (#3293)

An appeal is a free-text IC ask lodged with an organization: any character may
lodge one (no membership required), members read and sign onto it to show
support, and leadership resolves it with a written answer. "Appeal" is the
canonical term — "petition" stays reserved for the unrelated OOC staff-contact
ticket (`world.player_submissions.models.Petition`); see ADR-0231.

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `OrgAppeal` | A free-text ask lodged with an org | `organization`, `petitioner_persona`, `title`, `body`, `state` (`OrgAppealState`: `OPEN`/`GRANTED`/`DECLINED`/`WITHDRAWN`), `resolution_text`, `resolved_by_persona` (nullable), `created_at`, `resolved_at` |
| `OrgAppealSignon` | A member's public show of support for an open appeal | `appeal`, `member_persona`, `note`, `created_at` — unique per (appeal, member) |

**Lifecycle** mirrors `GroupStoryRequest` (`stories/models.py` #2119) — a
sibling shape for a different target (org vs. GM pool), not a generalization
of it: `OPEN` → `GRANTED`/`DECLINED` (leadership, written answer) or
`WITHDRAWN` (petitioner). A DB-level partial unique constraint enforces one
`OPEN` appeal per (organization, petitioner) — the constraint is the contract;
`appeal_services.py` does not pre-check it, but `LodgeAppealAction` catches the
resulting `IntegrityError` and surfaces a friendly refusal (mirrors
`InviteToEventAction`'s `EventError.INVITE_DUPLICATE` pattern).

FK direction (ADR-0010): `OrgAppeal`/`OrgAppealSignon` are the
specific/dependent request models; they point at the general primitives
(`Organization`, `scenes.Persona`) with no back-reference from either.

**`appeal_services.py`:**

- `lodge_appeal(*, organization, petitioner_persona, title, body)` — creates
  an `OPEN` row. No `is_established_or_primary` gate (unlike
  `apply_to_organization`) — lodging is not membership.
- `signon_appeal(*, appeal, member_persona, note="")` — idempotent
  get-or-create; requires an active membership (`NotOrganizationMemberError`)
  and an `OPEN` appeal (`AppealNotOpenError`).
- `resolve_appeal(*, appeal, verdict, resolution_text, resolver_persona, is_staff=False)`
  — requires a `can_resolve_appeals` rank (`can_resolve_org_appeals`) or
  `is_staff=True`; raises `NotAuthorizedToResolveAppealError`,
  `InvalidAppealVerdictError`, or `AppealNotOpenError`.
- `withdraw_appeal(*, appeal, petitioner_persona)` — petitioner-only
  (`NotAppealPetitionerError`) while `OPEN`.
- `can_resolve_org_appeals(persona, organization)` — active-membership +
  `rank__can_resolve_appeals` check, mirrors `houses.services.is_org_leader`.

**Across a block or an IC mute (#5846).** An appeal is made to an organization and not to
one person, so a block or a mute never refuses it. The appeal stands, and the petitioner
reads the same line as anybody else. A leader whose block or mute covers the petitioner is
not shown the open appeal, on the web list or in `appeal list`, and gets no notice of it
(lodging sends no notice to anybody). Every other leader is shown it and can answer it. The
same rule holds for a member who only signs on. It is the rule for waiting invitations:
`asks_hidden_from_members` asks `closed_waiting_ids`, the row stays, answering by its
number still works, and an answered appeal is listed again. An application to join is held
to the same rule in `/api/societies/offers/`. An invitation is made to one person, so
`invite_to_organization` refuses it across a block or mute. A player with several characters
in the organization still sees it when one of them is not covered. Staff see every appeal.

**No mechanical rewards** — the written answer is RP; an org acts on a
granted appeal through existing levers (`OrgTask`, standing, coin). Composed,
not wired, in this PR.

**Actions** (`actions/definitions/org_appeals.py`, all `target_type=SELF`,
`category="social"`): `org_appeal_lodge` (`LodgeAppealAction`),
`org_appeal_signon` (`SignonAppealAction`), `org_appeal_resolve`
(`ResolveAppealAction` — `verdict` kwarg is `"grant"`/`"decline"`, `answer`
becomes `resolution_text`), `org_appeal_withdraw` (`WithdrawAppealAction`).

**Telnet** (`commands/organizations.py`, `CmdAppeal`, key `appeal`, a sibling
namespace to `CmdOrg` — not a subverb of it, since its default grammar lodges
rather than listing subverbs): `appeal <org>=<title>/<body>` (lodge),
`appeal list <org>` (read, member + own-appeal gated), `appeal signon
<id>[=<note>]`, `appeal resolve <id>=grant|decline/<answer>`, `appeal
withdraw <id>`.

**DRF** (`OrgAppealViewSet`, `/api/societies/appeals/`): list/retrieve
(queryset = active members of the org + the petitioner's own appeals,
mirrors `tasking/views.py`'s `OrgTaskViewSet` member-gated board read),
`create` (lodge), and detail actions `signon`/`resolve`/`withdraw` — all
dispatch through the matching Action (ADR-0001), the same seam telnet uses.

**Frontend** (`frontend/src/orgs/`): `AppealsPanel` on the members-only
`OrgPage` (list + sign-on dialog + leadership resolve dialog — every member
sees the Resolve button, the backend enforces the rank/staff gate and a
non-privileged attempt surfaces as a toast error); `LodgeAppealDialog` on the
public `DossierPage` (readable by any authenticated player, except that a covert
organization's answers its members and staff only — the "Appeal to
`<org>`" surface for an outsider who isn't a member).

---

## Proclamations

A proclamation (#2842, ADR-0178) is a public position that each society judges.
`proclamations.issue_proclamation` rolls the first seeded check of Persuasion,
Diplomacy, Oratory and Etiquette, at the level of the speaker's scene plus
`levels_above` (#5405). The stance's six axes are compared with each society's
principles:

- A society that agrees gains nothing from a failed roll, and more the better the
  roll.
- A society that disagrees cools whatever the roll. A good roll softens the loss
  and a botch deepens it.

Speaking for an organization requires a rank with `can_manage_ranks`. The prose a
player writes is shown and never read by any rule. A domain edict is a
proclamation that also leaves a standing policy
([houses.md](houses.md#domain-edicts-2842-adr-0178)).

`GET /api/societies/proclamations/` is readable by any signed-in player.
`POST /api/societies/proclamations/proclaim/` issues one through
`IssueProclamationAction`, so a captured, unconscious or dead speaker is refused
(ADR-0246). The `proclamations` seed cluster holds the stances and edict kinds.

## Principles System

Six value axes on a -5 to +5 scale. Organizations can override society values.

| Principle | Negative (-5) | Positive (+5) |
|-----------|---------------|---------------|
| `mercy` | Ruthlessness | Compassion |
| `method` | Cunning | Honor |
| `status` | Ambition | Humility |
| `change` | Tradition | Progress |
| `allegiance` | Loyalty | Independence |
| `power` | Hierarchy | Equality |

---

## Key Methods

### Organization

```python
from world.societies.models import Organization

# Get effective principle (override or inherit from society)
org.get_effective_principle("mercy")  # Returns int (-5 to +5)

# Get effective rank title (override or inherit from org_type)
org.get_rank_title(1)  # Returns str, e.g., "Patriarch"
```

### OrganizationMembership

```python
from world.societies.models import OrganizationMembership

# Get the title for this member's rank
membership.get_title()  # Delegates to org.get_rank_title(self.rank)

# Validation: only primary or established personas can join
membership.clean()  # Raises ValidationError for temporary disguises
```

### SocietyReputation / OrganizationReputation

```python
from world.societies.models import SocietyReputation

# Get named tier from hidden numeric value
reputation.get_tier()  # Returns ReputationTier enum member
reputation.get_tier().display_name  # "Favored"
```

### OrganizationReputationEvent: why a reputation moved (#4448)

**The loss lever and the fame lever (#5381).** `scale_gain=True` on either bump function
means the change is raw and takes the lever for its sign, once: a gain takes the gain lever
(#4394) and a loss takes `reputation_loss` / `general` (`reputation_loss_percent`,
`scale_reputation_loss`; Shameless is +100, and at -100 or lower nothing is lost). The
award loops (a renown award's societies, `apply_archetype_society_reputation`,
`extend_deed_awareness`) scale their own changes through `ReputationLevers` before writing
with `scale_gain=False`, so a deed records what moved and nothing is scaled twice. A ripple
to a related organization, a character-creation seed and a staff edit
(`set_organization_reputation`, the admin) pass `scale_gain=False` and are never scaled.
`reverse_secret_exposure` gives back the unscaled amount. Fame gained takes `fame_gain` /
`general` through `fame_gain_for(persona, amount)`, called at the four places fame is
added (a renown award, a spread deed, a mission report, a paid fame display); decay and a
loss are never scaled, and a renown award still reports the deed's own fame.

Every change to an organization's reputation of a persona is recorded. `bump_organization_reputation(persona, organization, delta, *, cause, <citation>, scale_gain=True)` is the one writer; in the same transaction as the clamped value change it writes one `OrganizationReputationEvent` (`cause`, the applied `amount`, `tier_before`/`tier_after`, and the citation the cause needs). No event is written when the clamp changes nothing. `clean()` enforces the citation per cause (`NpcRegardEvent`'s shape):

| Cause (`OrganizationReputationCause`) | Cites | Writer |
|---|---|---|
| `SECRET_EXPOSED` / `SECRET_REVERSED` | `secret` | `secrets.services._apply_relational_exposure` / `reverse_secret_exposure` |
| `STAKE_RESOLVED` | `stake_resolution` | `stories.services.stake_resolution._write_faction_standing` |
| `LEADER_DECLARATION` | `standing_declaration` | `standing_services.declare_standing` (the audit row is created first, `delta_applied` filled after the write) |
| `CHARACTER_CREATION` | nothing | character creation's questionnaire and enemy seeds |
| `GANG_TURF` | nothing | `gang_turf.complete_gang_turf` |
| `STAFF_ADJUSTMENT` | nothing | `OrganizationReputationAdmin.save_model` and the staff estate editor |
| `DEED_NAMED` | `legend_entry` (story/scene deed) or `mission_deed` (mission award) | `named_organizations.react_to_named_organizations` (#4473, below) |
| `RELATED_ORGANIZATION` | `source_event` | `renown._ripple_to_related_organizations` (#4473, below) |

`OrganizationReputationAdmin.save_model` routes an edited `value` through the writer as `STAFF_ADJUSTMENT` (no admin edit skips the record); the change history is a read-only inline.

**Reason lines.** `societies/reputation_reasons.py` builds what a player reads: the tier after the change plus staff-authored copy per cause (`OrganizationReputationReasonLine`, one row per cause, tokens `{tier}` `{title}` `{organization}` `{other_tier}` (the other organization's tier after its own change, for a related-organization change); a bracketed placeholder until authored; the Required-content panel lists the live causes still unauthored). A leader declaration shows the leader's own public citation. A secret's reason never names the secret or who spread it. The sheet payload carries up to three lines per organization (`standing.reputations[].reasons`) for the owner and staff only; a friend allowed to see the tier gets none. A tier change on a player-run persona sends a RENOWN narrative message (`notifications.notify_reputation_tier_change`), except for a character-creation seed. `explain_leaf_for_staff` adds up to three recent causes to a reputation leaf's staff reason, one per line: the tier line, then "Moved by: ...", then "Earlier: ...". It is read by the Faction Rules page's "Test a character" rail and, since #4448, by the standoff GM panel's "Why" column (`GMFactionRuleView.why`, built in `standoffs/services/gm_view.py`; the panel showed no Why column before).

### Deeds name organizations; rivals and allies react (#4473, slice 2 of #4339)

**Naming.** Authors name the organizations an act harmed or helped where the act is defined:
`NamedOrganization` rows (one table, exactly one owner, as `FactionRule`) on a
`MissionRenownAward` (inline on its admin page) or on a `LEGEND_AWARD` `ConsequenceEffect` (inline
on the new `ConsequenceEffectAdmin` page, linked from the Consequence's effect rows). A row has
`organization`, `role` (`NamedOrganizationRole` HARMED/HELPED), `only_if_exposed` (harmed rows only;
a CHECK and `clean()` refuse it on a helped row) and, on consequence rows only, `base_amount`. The
inline shows each organization's effective principles and an estimate (staff only).

**Size.** `named_organizations.reaction_total`: `sign * base + adjustment`, never across zero.
`base` is `RenownMagnitudeAward.named_organization_award` for the award's magnitude (blank = the
`MAGNITUDE_NAMED_ORGANIZATION_AWARDS` default) on a mission, or the row's `base_amount` times
`_tier_multiplier(outcome success level)` on a consequence. The adjustment is the deed's archetype
vectors against the organization's *effective* principles (`Organization.get_effective_principle`:
override, else society, else 0 for a standalone organization; `_archetype_dot_product` reused
through an adapter), times `NAMED_ORG_PRINCIPLE_SCALE`, signed toward approval and capped at half
the base. The organization's current opinion of the character never changes the size, and a
reputation change never makes the character associated with the organization.

**When it reacts.** One phase, `renown._apply_named_organization_reputation`, runs in
`_apply_renown_award` beside the archetype phase (a mission award never goes through the scene's
reach check, so it reacts at once). `create_legend_event(named_reactions=...)` runs the same
`react_to_named_organizations` per entry once `route_deed_reach` has decided the act
(`DeedReachResult.contained` / `.kept_private`, mapped to `NamedActReach`):

| Act | Harmed organization | Helped organization |
|---|---|---|
| Open (news, a leaked scandal, or any mission award, or no scene) | reacts at once, citing the deed (`DEED_NAMED`) | reacts at once |
| Harmed row with `only_if_exposed` | a victim on a new secret about the actor, severity = the size the act carried, level the largest default that fits | n/a |
| Contained (the reach check minted a secret) | a victim on that secret, level default (`copy_harmed_organizations_to_secret`, called by `_mint_contained_secret`) | does not react |
| Kept private (private, unremarkable, no secret) | a victim on a new secret about the actor | does not react |

`DeedOrganization` stores which organizations a deed named (a `LegendEntry` for a scene or story
deed, a `MissionDeedRecord` for a mission award, since an award with no risk mints no legend
entry); the contained-secret copy reads it.

**Rivals and allies.** `OrganizationRelation` (`organization` reacts to `toward`; `kind`
RIVAL/ALLY; `share_percent` 1 to 50, default 25; one-directional, unique per pair) is authored on
the Organization admin page ("Reacts to changes with", plus a read-only list of the organizations
that react to this one). After `bump_organization_reputation` records a change from play it
applies each follower's share of the amount actually applied (same way for an ally, opposite for a
rival, rounded) through the same writer as `RELATED_ORGANIZATION` citing the source event, not
scaled again by the gain lever. One step only: `NON_RIPPLING_CAUSES` (a ripple, a character-creation
seed, a staff adjustment) never ripple. `OrgPact` is not read (player diplomacy, made and broken in
play). The reason line reads "because {organization} ..." from the source event, and the GM "Why"
shows the source change, its tier move and the relation's share.

### On the organization's business (#2731, ADR-2731)

`world.societies.on_business.is_on_organization_business(character_sheet, organization) -> bool`
is the one test of whether a character is doing the organization's work. It is true when any
one of three holds:

- **Place.** She stands in a room the organization owns (`LocationOwnership`, active), or leases
  as `TENANT` or `TRUSTEE` (a `GUEST` key does not count; a lease counts until its `ends_at`),
  or in an area it holds (the area chain is walked up from her room). An override of the
  area's holder on a more specific room is not modelled.
- **People.** A person she is dealing with is one the organization has an opinion of. She is
  dealing with the people who share her room's active scene and the active participants and
  opponents of her running combat, each judged by the persona they show now (a temporary
  mask counts as the mask). The organization has an opinion when its `OrganizationReputation`
  for that persona is outside the Unknown band (-99..99), friend or foe, or when its head holds
  a nonzero `NpcRegard` of that persona. Only a Court covenant has a head (its leader's primary
  persona), so for any other organization only reputation counts.
- **Commission.** An ACTIVE `MissionInstance` she takes part in whose `source_offer.role`
  fronts the organization (`faction_affiliation`; a room-trigger run has no offer and counts for
  no one), or an ACTIVE `Story` she has an active `StoryParticipation` in that names the
  organization as a subject: an active `StoryProtectedSubject` row (story-level or
  beat-level) whose `subject_organization` is it. A story may name any number of
  organizations and each one counts (owner ruling 2026-12-11: "Any named org counts"). A
  beat's `Stake` rows are not read: a stake is a wager a player may opt into, not a statement
  of whom the story touches, and reading them would walk every beat of the story.

Readers: `_anchor_ambiently_active`'s ORGANIZATION arm (`world.magic.services.resonance`, the free
boost of an organization thread) and `can_engage_membership`'s COURT arm
(`world.covenants.handlers`). Only the organization's own row counts: a thread on another
organization stays off. Every read comes from a cached list on a parent row, cleared by its
writers through `PopsParentRowsMixin` (ADR-0298), so a repeat read runs no query:
`Organization.cached_ownership_rows` / `cached_tenancy_rows`
(cleared by `LocationOwnership` / `LocationTenancy`), `Persona.cached_organization_reputations`
(`OrganizationReputation`), `Persona.cached_active_regards_held` (`NpcRegard`),
`CharacterSheet.cached_mission_participations` (`MissionParticipant`) and
`CharacterSheet.cached_story_participations` (`StoryParticipation`) and
`Story.cached_active_protected_subjects` (`StoryProtectedSubject`, whichever writer adds,
deactivates or moves a row: the telnet `story protect`, the `protected-subjects` API or the
admin inline). A mission's or story's status is read off the identity-mapped instance, which
follows its own saves. `Persona.cached_organization_memberships` (`OrganizationMembership`)
is the list a room's standing check reads to learn which organizations a face belongs to
(#5557).

### LegendEntry

```python
from world.societies.models import LegendEntry

# Total legend = base + all spreads
entry.get_total_value()  # base_value + sum(spreads.value_added)
```

---

## Membership Lifecycle

Generic (non-covenant) organizations use a rank-based lifecycle defined in
`world.societies.membership_services`. Covenants have their own lifecycle and are
rejected by these services/actions.

### Service functions

```python
from world.societies.membership_services import (
    ensure_default_rank_ladder,
    base_rank_for_organization,
    active_membership_for_persona,
    join_organization,
    leave_organization,
    invite_to_organization,
    apply_to_organization,
    accept_invitation,
    decline_invitation,
    accept_application,
    decline_application,
    promote_member,
    demote_member,
    expel_member,
)
```

- `ensure_default_rank_ladder(organization)` creates tiers 1–5 if absent; top tier gets all capability flags.
- `join_organization(organization, persona, *, rank=None, vacancy=None)` admits at the lowest tier (5), or at `rank` when it is one of this organization's rungs, after checking blocks and persona validity. Character creation's finalize calls it for a card's `DistinctionOrganizationGrant` (#4852) and skips an `OrganizationMembershipError` there.
- `renown.apply_starting_prestige(char_dist)` (#4852) pays a card's `DistinctionPrestigeGrant` to the primary persona through `award_deed_prestige`, once, from creation's finalize; returns the amount, 0 without a grant.
- `invite_to_organization(...)` / `apply_to_organization(...)` create pending offers.
- `accept_invitation(offer, persona)` / `accept_application(offer, actor_persona)` promote the offer to a membership.
- `leave_organization(membership)` records a voluntary departure (`left_at`).
- `expel_member(target, actor)` records an expulsion (`left_at` and `exiled_at`).

Leaving and expulsion keep the row, so a reader that asks who belongs now starts from
`OrganizationMembership.objects.active()` (also `persona.organization_memberships.active()`),
the one spelling of "neither left nor expelled" (#5692). Three readers use past memberships
on purpose: the names in an organization's ledger (`currency.views._member_face_names`),
`renown.recompute_members_prestige_from_orgs_for_orgs`, which redoes a former member's
readout so the organization's share falls off it, and `OrganizationMembershipViewSet`,
a player's own history (`?is_active=`). `secrets.services.reveal_leveraged_secret` also reads
them: a revealed secret reaches the societies of the organizations its subject has left.
- `promote_member(target, actor)` / `demote_member(target, actor)` move a member one tier, gated by `can_manage_ranks`.

Every path that creates an `OrganizationMembership` applies the organization's
codex grants to the new member: the join service (`join_organization`, via
`codex.services.apply_organization_codex_grants`), the Organization change form's
membership inline (`OrganizationAdmin.save_related`), and the standalone
`OrganizationMembershipAdmin` add form (`save_model`). See the Admin section below
and `docs/systems/codex.md`'s `OrganizationCodexGrant` row (#3788).

### Player actions and telnet command

All major transitions are actions on the shared `action.run()` / `dispatch_player_action()` seam:

| Action key | Telnet usage | Purpose |
|------------|--------------|---------|
| `org_invite` | `org invite <name> in <organization>` | Invite a persona to join |
| `org_apply` | `org apply <organization>` | Apply to join an organization |
| `org_join` | `org join <organization>` | Accept a pending invitation |
| `org_leave` | `org leave <organization>` | Voluntarily leave the organization |
| `org_promote` | `org promote <name> in <organization>` | Move a member up one tier |
| `org_demote` | `org demote <name> in <organization>` | Move a member down one tier |
| `org_expel` | `org expel <name> from <organization>` | Remove a member from the organization |

`CmdOrg` routes `org <subverb>` through the same dispatcher the web UI uses.
Invitation accept/decline also flows through the existing `accept org` / `decline org`
offer registry (`commands/offer_registry`) with `OrgInviteHandler` registered under
keyword `org`.

### Ritual-dispatched induction (#1868)

Alongside the plain `org_invite`/`org_join` path above, a member holding a rank with
`can_lead_rituals=True` may lead a ceremonial "Organization Induction" `Ritual`,
dispatched through the generic `world.magic` `RitualSession` machinery (the same
substrate Covenant Induction uses). This is an **additional**, optional path — the
plain invite/join path above is untouched and keeps working for every organization.

- `world.societies.membership_services.assert_initiator_can_lead_org_ritual` —
  draft-time validator; the first real consumer of `OrganizationRank.can_lead_rituals`.
- `world.societies.membership_services.induct_organization_member_via_session` —
  fire-time service; reuses `join_organization` unchanged.
- Telnet: `ritual draft "Organization Induction" invite=<candidate> organization=<name>`,
  then the candidate `ritual join <id>`, then the officiant `ritual fire <id>`. See
  `commands/ritual_adapters.py`'s `OrganizationInductionAdapter`.
- Covenant-kind organizations are rejected (they keep their own bespoke induction
  ritual via `world.covenants.services`).
- **Telnet-only for v1** — no web entry point exists yet, since no generic-Organization
  frontend exists at all (tracked under "Organization UI" in
  `docs/roadmap/societies.md`'s MVP list). Nothing here blocks adding one later.

### Standing Declarations (#3290)

An org leader (a rank with `can_declare_standing=True`) can officially declare a
persona favored or disfavored, a deliberate act distinct from the automated
consequences (secret reveals, gang turf, stake resolution) that are the only other
gameplay writers of `OrganizationReputation`.

```python
from world.societies.standing_services import declare_standing

declaration = declare_standing(
    organization=guild,
    target_persona=member,
    declared_by_persona=leader,
    direction=StandingDirection.FAVOR,  # or DISFAVOR
    citation="For tireless service to the guild.",
)
```

Gates, in order:

1. **Rank** — the declaring persona's active membership rank must carry
   `can_declare_standing`; else `NotAuthorizedToDeclareStandingError`.
2. **Target validity** — the target must be able to hold organization reputation at
   all (`is_established_or_primary`); else `InvalidStandingTargetError`.
3. **Consent (DISFAVOR only)** — DISFAVOR is antagonism and routes through the
   #2170 antagonism-consent seam: the target's All Antagonism `SocialConsentCategory`
   (`STANDING_DISFAVOR_CONSENT_CATEGORY_KEY` = `ANTAGONISM_CATEGORY_KEY`, #5412; it read
   Hostile before) must admit the declaring persona (`world.consent.services
   .consent_blocks_targeting`) — the same category
   `world.secrets.services.accusation_permitted` consults for the frame-job
   denounce gate, reused rather than minting a new category. FAVOR is pure
   benefit and skips this gate entirely. Refusal: `StandingConsentBlockedError`.
4. **Rate limit** — at most one declaration per (organization, target_persona) per
   IC `GameWeek` (`world.game_clock.week_services.get_current_game_week`); else
   `StandingRateLimitedError`.

The delta itself is a PLACEHOLDER magnitude (`STANDING_DECLARATION_FAVOR_DELTA` /
`STANDING_DECLARATION_DISFAVOR_DELTA`, `constants.py`) applied through the existing
`bump_organization_reputation` — `declare_standing` never writes
`OrganizationReputation` directly. `StandingDeclaration.delta_applied` records the
actual clamped move (old value → new value), which can be less than the nominal
delta near the ±1000 ceiling/floor.

**Action + telnet:** `declare_standing_action` (key `declare_standing`) takes
`target`, `organization_id`, `direction`, `citation` kwargs; `CmdOrg` gains
`org favor <person> in <organization>=<citation>` / `org disfavor <person> in
<organization>=<citation>` subverbs routing through the same dispatcher every
other `org` subverb uses.

**Web:** the OrgPage Standing Declarations panel (`frontend/src/orgs/pages
/OrgPage.tsx`) lists the org's public declaration history and, for a viewer whose
own membership in that org carries `can_declare_standing`, offers a
`DeclareStandingDialog` (`frontend/src/orgs/components/DeclareStandingDialog.tsx`)
that dispatches through the generic `POST /api/actions/characters/{id}/dispatch/`
seam (registry key `declare_standing`) — the same path `PersonaContextMenu`'s
Challenge/Identify menu items use for a registry action with no `ActionTemplate`.

### DRF endpoints

Read-only endpoints under `/api/societies/`:

| Endpoint | Viewset | Purpose |
|----------|---------|---------|
| `/organizations/` | `OrganizationViewSet` | Organizations the requester belongs to (staff see all); `?name=` filters iexact (family-org resolve) |
| `/memberships/` | `OrganizationMembershipViewSet` | Current memberships, excluding covenants |
| `/ranks/` | `OrganizationRankViewSet` | Rank ladders for visible organizations |
| `/offers/` | `OrganizationMembershipOfferViewSet` | Offers owned/received/org-visible to the requester; `respond` detail action (#3412) — `POST /offers/{id}/respond/` with `{"response": "accept"\|"decline"}` dispatches the `membership_services` accept/decline functions (INVITE → requester owns `to_persona`; APPLICATION → requester holds an invite-authorized membership; no staff bypass, matching telnet) and returns the updated offer |
| `/reputations/` | `OrganizationReputationViewSet` | The requester's active persona's org reputations (standing) — `{id, persona, organization, organization_name, tier}`, tier only, self-scoped (#1446) |
| `/standing-declarations/` | `StandingDeclarationViewSet` | Public favor/disfavor declaration history (#3290) — `{id, organization, organization_name, target_persona, target_persona_name, declared_by_persona, declared_by_persona_name, direction, citation, created_at}`; **public** (unlike `/reputations/`), no `delta_applied` (mirrors the reputation viewset's "tier only, never the raw value" convention); writes go through `declare_standing_action`, never a POST here |
| `/appeals/` | `OrgAppealViewSet` | Appeals to organizations (#3293) — list/retrieve is members + own appeals; `create` lodges, `signon`/`resolve`/`withdraw` detail actions dispatch through the matching Action |
| `/crown/<city_id>/` | `CrownView` (#4061) | The city's crown, the open bid (tally hidden until close), the last closed bid's tally, the viewer's own vote and weight, `may_call` |
| `/deeds/` | `DeedViewSet` (#3466) | Public read of every active `LegendEntry` — any authenticated player, including deeds belonging to a persona they don't play (legend is public, like proclamations); `honor` detail action — `POST /deeds/{id}/honor/` `{journal_title, journal_body}` amplifies this deed. Payload includes `ceiling` (double the deed's `original_base_value`)/`headroom` and `can_honor` (eligibility preview scoped to the requester's own active persona) |
| `/events/` | `LegendEventViewSet` (#3466) | Public read of `LegendEvent` rows; `establish` detail action — `POST /events/{id}/establish/` `{honoree_persona, deed_title, journal_title, journal_body}` mints a fresh deed under that event. Both actions dispatch through `PerformRitualAction` against the seeded "Rite of Honors" ritual, never `honor_deed` directly — mirroring `world.magic.views.RitualPerformView`, so telnet and web converge on one action |

All covenant-backed organizations are excluded from the membership/rank/offer endpoints.

**Realm pages (#3725, [realms.md](realms.md)):** `/api/realms/<slug>/organizations/` serves
a realm's non-covert organizations to anyone through `OrganizationShopWindowSerializer`
(name, words, colours, sigil, description, kind, society; nothing else), a covert kind
only to its own members; `/api/realms/<slug>/notables/` serves the realm's two boards
from `ranking_services.get_realm_renown_top_n` / `get_realm_legend_top_n` (Active-roster
PRIMARY personas whose sheet is from the realm; renown = `total_prestige` × fame-tier
multiplier with no society lens; labels from the global `RankingBandLabel` set; the
value never renders). Diegetic `RankingDisplay` boards are untouched.

**How high a face stands (#6166):** `ranking_services.standing_steps(persona)` gives 0 to 3. The
first in a society has 3, places 2 to 5 have 2 and places 6 to 20 have 1, counting members on the
public Active roster and only in a society with ten of them. A face with no prestige has no place. A seated empire or kingdom gives its
holder 3, a duchy 2, a march or county 1, and only while they wear their own face. The best one
counts. The Fashion Review reads it.

---

## Key Constraints

- Only personas with `persona.is_established_or_primary` (PRIMARY or ESTABLISHED) can:
  - Hold organization memberships
  - Have reputation with societies or organizations
- Temporary disguises are rejected via `clean()` validation on save
- `OrganizationMembership` has a unique constraint on `(organization, persona)`
- `SocietyReputation` has a unique constraint on `(persona, society)`
- `OrganizationReputation` has a unique constraint on `(persona, organization)`
- `StandingDeclaration` has a unique constraint on `(organization, target_persona, game_week)` (#3290 rate limit)

---

## Admin

All models registered with Django admin:

- `SocietyAdmin` - Principle fields grouped in fieldsets, `OrganizationInline` for child orgs
- `OrganizationTypeAdmin` - Rank title management
- `OrganizationAdmin` - Collapsible principle/rank overrides, `OrganizationMembershipInline`,
  and an `OrganizationCodexGrantInline` ("Codex grants: what every member knows") that mixes
  in `codex.admin.GrantReachOnSaveMixin` so a newly authored grant row reaches current members
  on save; a new membership row on this page applies the organization's codex grants to the
  new member (`OrganizationAdmin.save_related`, via the module-level
  `apply_grants_to_new_memberships` helper) (#3788)
- `OrganizationMembershipAdmin` - With effective title display; a membership created here
  (not edited) applies the organization's codex grants to the new member (#3788)
- `SocietyReputationAdmin` / `OrganizationReputationAdmin` - With tier display
- `DistinctionPrestigeGrantAdmin` / `DistinctionOrganizationGrantAdmin` (#4852) /
  `DistinctionOrganizationTieAdmin` (#4856) - The finalize grant sidecars, raw id to the distinction (the paste's `+150 prestige` token makes a
  prestige grant too); `OrganizationAdmin` shows and filters `admits_player_characters`
- `StandingDeclarationAdmin` (#3290) - `delta_applied` visible for staff dispute resolution (the player-facing API omits it)
- `LegendEntryAdmin` - With total value, spread count, `LegendSpreadInline`
- `LegendSpreadAdmin` - With society reach tracking

## Turf (#2862, ADR-0185; every rung #4060)

Who holds a piece of criminal ground, and how firmly. `Turf` (renamed from
`NeighborhoodTurf` in #4060) is one row per **site**: an outdoor `RoomProfile` (a
crew's corner) or an `Area` at NEIGHBORHOOD, WARD or CITY level (a gang's, a crime
family's, a criminal empire's), exactly one of the two (`CheckConstraint` +
`clean()`). Never a building or an indoor room: rooms are deliberately not
normalized to outdoor space so players can build without limit, and counting them
would reward building nonsense rooms to manufacture turf (maintainer ruling,
2026-09-29). `controlling_org` + `grip` (0-100). `turf_services.apply_turf_push(org,
site, amount)` owns the arithmetic — uncontested ground is claimed outright, the
holder's own pushes deepen grip, a rival's erode it, and grip breaking flips control
to the pusher at a deliberately shallow `FLIP_START_GRIP` (freshly taken ground is
loose). The telnet `turf` status lists every held rung over the spot, corner first.

Control is consequential, which is what makes turf worth fighting for:

- **Guard pressure** — grip writes the site's `StatKey.CRIME` cascade modifier
  (`_sync_crime_modifier`: the room's own row for a room turf, the area's for an
  area turf), and `justice.pipeline.maybe_guard_encounter` scales its trigger
  chance by it (via `locations.services.area_stat_total`, which sums every rung
  above). A corner under a crew, a gang and a family reads all three.
- **Revenue** — the site's `CRIME_KICKUP` streams and its `income_stream` (kind
  `TERRITORY`, the base value of the ground: see Territory below) re-target to the
  controller (`retarget_territory_streams`; per-row saves; never a bulk `.update()`,
  which the identity map would not see). A Domain's own TERRITORY stream on the same
  area belongs to the legitimate ladder and never follows a flip.
- **Retaliation** — a push against held ground opens a `Gang Retaliation` THREAT
  crisis (CRIMINAL_ORG audience) against the *pusher*: pay tribute, run the
  "Hold the Corner" mission, or wait and bleed grip.

## Territory (#4060 slice 1; ADR-0319)

**Land units** are staff-built outdoor rooms (`RoomProfile.is_outdoor`). Two ladders of
control (`societies.constants.ControlKind`) may hold the same ground at once and both
yield from it: **legitimate** control descends (a `Domain` on any rung, a Lord Mayor's
city down to a barony); **criminal** control ascends (a `Turf` on a corner, a
neighborhood, a ward, a city). Land yields at the **lowest controlled rung of each
kind**: `territory.territory_units(site, kind)` counts the outdoor rooms under the site
minus those a lower rung of the same kind holds (a barony's rooms do not pay the duchy
again; a crew's corner does not pay its gang again). Higher rungs earn through fealty
tithes, which is what the ladder is for (ADR-0319).

Every held rung carries one `OrgIncomeStream` of kind `TERRITORY` (`Turf.income_stream`,
`Domain.territory_stream`; `OrgIncomeStream.room_profile` anchors a crew's), created or
retargeted by `ensure_turf_stream` / `ensure_domain_stream`; the weekly economy's new
`territory` phase runs `ensure_territory_streams()` before income accrues, so rungs that
predate #4060 need no backfill. New stream names reserve a `domain:<pk>` or `turf:<pk>`
suffix within the 100-character limit: display labels may repeat or truncate, but
separate rungs must keep separate pools. On an ownership change, an existing stream
gets that suffix as it moves, preserving its row and accumulated pool; other existing
names are left alone. At accrual (`currency.services.accrue_income_stream`) the
stream's gross is recomputed: `units × TERRITORY_BASE_PER_UNIT × multiplier`, the
multiplier a Domain's `income_multiplier` (prosperity / 50, crisis-scaled) or a Turf's
`grip / 100`; the stored `gross_amount` is last cycle's figure for display. It pools and
is collected like every other stream (ADR-0081); nothing here lands money.
`TERRITORY_BASE_PER_UNIT` (`currency/constants.py`) is a PLACEHOLDER.

**Developments (#4060 slice 2, ADR-0320).** A `DomainHolding` is the physical,
income-generating thing a family possesses (a farm, a quarry, an inn, a ship, a
tollhouse), standing on a site its kind names: LAND (an outdoor room under the domain,
occupying `units_required` of the domain's land units, which then pay through the
holding's own stream instead of the base rate), BUILDING (a `Building` under the domain,
ships included, no units), or ABSTRACT (the pre-#4060 shape). A farm
(`HoldingKind.requires_field`) sits on agriculture's FIELD feature: one farm grows food
there and pays coin here. Yield scales by `level × standing / 50` on top of prosperity;
a holding of a sited kind that stands nowhere yet yields nothing. See houses.md.

## The crime ladder (#4061, ADR-0323)

The noble ladder continued downward from Barony, derived from what an organization holds
(`societies.constants.CrimeTier`, `crown.crime_tier(org)`): a **crew** holds an outdoor
room, a **gang** a neighborhood, a **crime family** a ward, and the **Criminal Empire** is a
city's crown, a recognition on a family won by vote rather than ground taken. Never
authored: a gang that takes a ward reads as a family, one that loses its last neighborhood
falls back to a crew. Names of the heads (Crimelord, Crime King / Queen) are the org types'
rank titles, data.

**The vote (`societies.crown`).** `criminal_wards(city)` are the WARD areas under the city
somebody criminal holds; lawful (Mayor-held) wards are excluded from the count. The head of
an organization holding a strict majority of them, own plus vassals (`may_call_vote`,
`wards_held` walks `vassals_of` recursively), may `call_crown_vote`, during a sitting term
too (the ouster). A `CrownBid` stays OPEN for a real month (`CROWN_VOTE_DAYS`) and is
tallied only when it closes (`close_crown_bids`, the daily
`societies.crown_bids_close` cron). Every sheeted underworld character votes at the weight
of the highest seat they personally hold (`vote_weight`: over the sheet's personas' active
memberships, the best `CrimeVoteWeight` for (the org's tier, the rank rung); an associate
rung in a bigger organization is worth 0 and adds nothing; 0 may not vote); NPCs vote only
when a staffer puppets them. `cast_crown_vote` records one `CrownVote` per character sheet
at that weight, through whichever persona cast it (the paper trail an unmasking reads;
voting twice through an alternate persona is IC cheating, punished by staff: deleting the
vote in the admin is the invalidation), replaceable until the close; the tally is hidden
until then. Weights are seed data (`societies.seeds.seed_crime_vote_weights`, the
`underworld` cluster): family 20/3/3/0/0, gang 5/2/2/2/2, crew 2/1/1/1/1, empire as family.

**The crown.** A bid passes when weight for exceeds weight against. `recognize_crown`
deposes the sitting `Crown` (`deposed_at`), creates the new one (`term_ends_at` = a real
year, three IC years at 3:1), makes the family hold the city's `Turf` (grip at least
`CROWN_START_GRIP`), and swears every liege-less family holding a ward in the city, the
deposed family included and every family the old crown held only as crown, to the winner at
`CROWN_TITHE_PCT` (`swear_fealty`; a gang or crew genuinely sworn to a family keeps its
liege, so the crown's cut reaches it through the ladder). The winner's own oath to the old
crown is released first. Magnitudes PLACEHOLDER.

**Surfaces (slice 2).** Actions `call_crown_vote` (kwargs `organization_id`, `city_id`;
leadership-gated by `is_org_leader`) and `cast_crown_vote` (`bid_id`, `in_favor`; a staffer
puppeting an NPC casts the NPC's vote) in `actions/definitions/crown.py`; the telnet `crown`
command (`crown` status, `crown bid <family>`, `crown vote for|against`; the city is the
CITY ancestor of the caller's room); the read API `GET /api/societies/crown/<city_id>/`
(`CrownView`, `crown_views.py`): the sitting crown, the OPEN bid *without* its tally, the
last closed bid with its tally, the viewer's own vote and weight (the viewer is the
account's selected roster entry's sheet), and `may_call` (the viewer leads an organization
that holds the majority). Refusals are `crown.CrownError` with a `user_message`.

**Crew slots (slice 3).** The crime ladder's barony: a `CrewSlot` is an authored corner
under a gang (`gang`, `name`, outdoor `rooms`, `is_active`, `claimed_by`/`claimed_at`;
`clean` refuses indoor rooms). Staff author them; a player takes one at character creation
by naming a crew from a Family Template with `founds_a_crew`: the CG template payload lists
the open slots in the realm (`FamilyTemplateSerializer.crew_slots`, `crew_slots.open_crew_slots`),
the Lineage page offers them as "Corner", the draft stores `crew_slot_id`, the name-path
validator requires one, and `build_family_org(crew_slot=)` runs `claim_crew_slot`: Turf on
each room held by the new crew (`CREW_START_GRIP`), fealty to the slot's gang at the gang's
default tithe, the slot closed. The slot's gang is the liege, so no open-liege choice exists.
A claimed or inactive slot refuses (`CrewSlotError`). Authored in the admin (Crew Slots;
rooms are searched).

**Levies (#4060 slice 3, ADR-0321).** Every controller above a business takes its cut,
and it is never either/or: a tavern in a contested neighborhood pays the Lord Mayor's
**tax** (`LevyKind.TAX`, taken by whoever owns the Domain on that rung) and the gang's
**protection** (`LevyKind.PROTECTION`, taken by whoever holds the Turf on that rung, an
outdoor room included). A `Levy` names a rung and a `rate_pct`, never the taker, so the
take follows control the way kick-up does; `set_levy(site, kind, rate_pct)` sets one (0
switches it off). At accrual a holding stream's gross loses each applicable levy
(`levies.apply_levies`: the room's, then every rung up the parent chain; a contested rung
or the payer's own rung takes nothing; over 100 percent the takes scale down so the payer
never goes negative), and each take pools in the levy's own `LEVY` `OrgIncomeStream` on the
current controller, collected like any other (ADR-0081). A LEVY stream accrues nothing of
its own; `ensure_levy_streams()` (in the weekly `territory` phase) retargets streams to the
current controllers and zeroes their display total for the new cycle. A turf flip carries
PROTECTION levy streams (pool included) to the new holder; TAX streams never follow.

Gangs are ordinary `Organization` rows of the `gang` `OrganizationType`; an "NPC
gang" is simply one with no player members, not a separate model. Pushes are fed
by the GANG_TURF project machinery (`complete_gang_turf` tier completions ×
`TURF_PUSH_FACTOR`) and by turf missions' PROJECT reward lines. Surfaces:
`start_gang_turf` action, telnet `turf` / `turf push <crew>`. Seeded demo stage in
`world/seeds/underworld.py`.

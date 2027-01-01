# Societies glossary

**Society**:
A socio-political stratum within a Realm, defined by six Principle Axes; characters relate to it through their Personas (memberships, reputation, legend awareness).
_Avoid_: faction, org, culture.

**Organization**:
A specific group within a Society — a noble family, guild, gang, business, or standalone covenant — carrying rank titles and optional principle overrides. It belongs to (or stands apart from) exactly one Society.
_Avoid_: faction, guild (guild is one OrganizationType, not the general term).

**Patron** (`Organization.patron`, #5110, ADR-5110):
The god an organization stands behind: a nullable FK straight to
`worship.WorshippedBeing`, shown by the god's own name. A house's is written once, when
the house is defined, from the god picked on its charter's patron question, and changed afterwards
only by staff (`almanach_edit_house`'s `patron_being_id`, or the org admin).
_Avoid_: patron nickname (the per-house name for a god, #3776, is gone), patron deity FK
on Family (ADR-0268).

**Patron question** (`HouseCharterQuestion.sets_patron` + `patron_tradition`, #4205, #5110):
The one question per charter whose answer is the house's patron. It has no authored
options: its choices are the active gods of `patron_tradition` (a `WorshipTradition`)
whose Codex page is public, read by `creator.patron_choices`. A pick is a god's id and
travels as `patron_being_id`, never among the option picks.
_Avoid_: patron option, patron aspect (the choices are gods, not catalog rows).

**Charter option target** (`HouseCharterOption.being` / `codex_entry`, #4205):
What an authored answer IS: a god or totem (`being`) or a lore entry (`codex_entry`),
never both. A pick opens that page from every house surface (`target_entry_id`). The
target is a property of the catalog row, not a grant to anyone. Options belong to
ordinary questions only; a patron question takes none.
_Avoid_: free-text aspect (ADR-0101), a geas as a house aspect (a geas is a personal
Distinction, ruled #4205).

**OrganizationType**:
A template categorizing organizations and supplying their default five-rank title set (e.g. noble_family, guild, secret_society, covenant).
_Avoid_: org category, kind.

**Reputation / ReputationTier**:
A persona's hidden numeric standing (−1000 to +1000) with a Society or Organization. The raw value is never shown; players see only the named `ReputationTier` (Reviled … Unknown … Revered).
_Avoid_: standing, favor, rep score. The player-facing label of a persona's organizations on the sheet is **Organizations** (it read "Standing", #4448).

**Reputation event** (`OrganizationReputationEvent`, #4448):
One recorded change to a persona's reputation with an organization: the cause (`OrganizationReputationCause`), the amount actually applied, the tier before and after, and a citation of the record that caused it. Written only by `bump_organization_reputation`. Staff see the amount; a player sees a **reason line**, never a number.
_Avoid_: reputation log entry, standing event.

**Reason line**:
The one line a player reads for a recorded reputation change: the tier after the change plus staff-authored copy for the cause (`OrganizationReputationReasonLine`). A secret's reason line never names the secret or whoever spread it.
_Avoid_: explanation, reputation note.

**Named organization** (`NamedOrganization`, #4473):
An organization an authored act (a mission renown award or a LEGEND_AWARD story consequence) names as **harmed** or **helped**. It reacts to the act through the one reputation writer, sized by the act and adjusted by its own principles; a harmed one marked "only if exposed" reacts only if the act is exposed. The deed keeps a `DeedOrganization` record of whom it named.
_Avoid_: target organization, affected org.

**Organization relation** (`OrganizationRelation`, #4473):
Staff-authored, one-directional: organization F follows organization D's reputation changes by a share (1 to 50 percent), the same way as an **ally**, the opposite way as a **rival**. One step only. Not an `OrgPact` (player diplomacy made in play).
_Avoid_: enemy, alliance (that is `OrgPact`), faction link.

**On the organization's business** (`is_on_organization_business`, #2731, ADR-2731):
Whether a character is doing an organization's work right now: true while she is in a place it
holds, with a person it has an opinion of (friend or foe, or its head's regard), or on a
mission it commissioned or a story that names it as a subject (`StoryProtectedSubject`; every
organization a story names counts). One check that an organization thread's free boost and a Court
servant's engagement both read. The Court's own wording for the same thing is "on the master's
business".
_Avoid_: on a mission for the organization (a mission is only one of the three ways), org activity.

**Principle Axes**:
The six −5..+5 value axes — mercy, method, status, change, allegiance, power — that define a Society's (or Organization's) moral character; archetype vectors dot-product against them to produce reputation deltas.
_Avoid_: alignment, morals, stats.

**LegendEntry / Deed**:
A single notable accomplishment ("deed") earned by a persona, carrying a base legend value that further telling can extend up to a spread cap. Legend itself is the permanent, accumulating metric of remarkable accomplishment.

The bar is **"would bards make songs about this"** (#3463, ADR-0249). Legend is settled at the END of a story unit from what was at stake and what was held — never asserted at the moment of an act. Safe play mints **zero**, not less.
_Avoid_: renown, fame, "legend total" when you mean the advancement subset, advancement points.

**Settlement**:
The one seam that prices a deed: `world.societies.legend_settlement.settle_legend_for` (#4599, ADR-4599). Per participant it multiplies danger by worth by stage by fight size, using the percents in the `LegendSize` table, then stamps station and runs the standout pass. Every other system adapts its own world into this seam's system-agnostic inputs rather than minting directly. Authored amounts are ceilings on what it pays, never payouts.
_Avoid_: award, payout, granting legend.

**Legend size** (`LegendSize`, #4599):
A staff-editable row naming one percent the seam multiplies by: a scope, a severity, a stage, a fight size or an outcome degree. A missing row uses the placeholder default in `LEGEND_SIZE_DEFAULTS`. No call site holds a Legend amount of its own.
_Avoid_: multiplier, tuning constant.

**Fight size** (`FightSize`, #4599):
How big a fight is (skirmish, fight, major, battle). It scales only the beat share of a deed, never the story end.
_Avoid_: encounter tier, battle size.

**Notable foe** (#4599):
A boss or hero killer whose level is at least the party's average level. It pays everyone in the clash one separate deed, sized by the best the party reached (survived, wounded, defeated). Nobody earns more for damage or the killing blow.
_Avoid_: boss kill bonus.

**Station**:
`min(earner class level, threat level)`, stamped on each entry as `earned_at_level`. You cannot bank above your station, and you cannot bank by slumming. It is **not** folded into `base_value` — the tale is worth the same whoever tells it — and `station_multiplier()` is applied on read by the advancement gate, so retuning it never requires recomputing history. A station of 0 means the deed was won outside a perilous stakes contract and qualifies no advancement at any level.
_Avoid_: reach (a Renown axis on a different question), level, tier.

**Contribution**:
A `LegendContribution` row: what one character did during a staked unit, written at the `perform_check` chokepoint while a stakes contract is open. `success_level` is **server-only** and must never be serialized to another player. Read by settlement to find standouts.
_Avoid_: action log, roll history.

**Personal risk**:
Each earner's risk priced against their OWN level rather than the party average. It is the danger factor of a deed, with no floor: a character who was never in danger earns nothing however lethal the scene was to everyone else, and any real chance of death pays something. Table stakes for any Legend at all.
_Avoid_: party risk, effective risk (that is the contract-wide value).
_Avoid_: feat, achievement (Achievement is a separate system), accomplishment record.

**LegendSpread**:
A single instance of a deed being retold or embellished, adding value (clamped to the deed's remaining spread capacity) and widening which societies are aware of it.
_Avoid_: rumor, telling event, gossip record.

**Honor / Rite of Honors** (`LegendHonor`, `honor_deed`, #3466):
A character's paid, written testimony to another character's deed — a Golden Hare
surrendered, a public journal written, and legend added to `LegendEntry.base_value`, always
clamped to the ceiling the anchoring `LegendEvent.base_value` already proved (see
ADR-0252). Also the seam that *establishes* a fresh solo deed for an act the automatic
settlement never credited, when the honorer witnessed it. Unrestricted by life-state:
honoring a dead character's deed is by design, never a bug.
_Avoid_: **acclaim** — that word is taken: `ItemInstance.acclaim` is fashion esteem, whose
help_text says "NEVER legend." **Spread** — spread is reach (which societies become aware),
not size; an honor moves `base_value` directly, no spreading involved. **Deed story** —
`LegendDeedStory` is the free account anyone may write and rewrite about a deed; an honor's
mirrored journal costs a Hare and moves the number, the deed story does neither. Also NOT
`GiveDeathKudosAction`'s display name **"Honor a Death"** (OOC kudos to a player for how they
handled a death scene) and NOT `CeremonyHonoree` (the person a ceremony rite is held for).

**Renown**:
The live award *mechanism* — `fire_renown_award` reading an authored `RenownAwardConfig` (Magnitude / Risk / Reach / Archetypes) — that fires a deed's downstream consequences: fame buffer, permanent prestige, the legend `base_value`, and per-society reputation deltas. Distinct from Legend, which is the metric Renown feeds.

One event carries **three independent scales** (#676): Magnitude drives fame + prestige, Risk drives Legend, Archetypes drive reputation. They are orthogonal on purpose — a royal wedding is high Magnitude and NONE Risk: enormously famous, worth no Legend.

`risk` is a **declared wager, not a payout** (#3463, ADR-0249). It is the author's ceiling on how legendary an event type may be; Legend pays on the weaker of that declaration and the level-priced settled reality, and mints nothing at all without a settled context. An authored `risk=EXTREME` on a config with no stakes behind it pays zero.
_Avoid_: fame (fame is one output of Renown), reputation, the Legend total.

**OrganizationRank**:
A per-organization rung on the five-tier rank ladder (tier 1 highest, tier 5 lowest). Carries the diegetic name for that rung and capability flags (`can_invite`, `can_kick`, `can_manage_ranks`, `can_lead_rituals`, `can_declare_standing`). Generic organizations auto-create a default ladder from their `OrganizationType` titles on first save; covenants do not use this model. `can_lead_rituals` mirrors `CovenantRank.can_lead_rituals` (#708) but has no consuming org-ritual dispatch yet — see the needs-design follow-up on generic organization-ritual dispatch.
_Avoid_: rank row, rank level.

**Standing Declaration** (`StandingDeclaration`, #3290):
A leader's deliberate, audited act of officially declaring a persona favored or disfavored with an organization; it is the one player-facing writer of `OrganizationReputation` (every other write is an automated consequence: secret reveals, gang turf, stake resolution). Rank-gated (`OrganizationRank.can_declare_standing`); DISFAVOR additionally requires the target's All Antagonism consent group (#2170, #5412, the same category the frame-job denounce gate consults); rate-limited to one per (organization, target persona) per IC week. The delta applies through the existing `bump_organization_reputation`, and the declaration row is an audit trail, never a parallel writer. Public by design, unlike the hidden reputation value it moves.
_Avoid_: standing bump (that conflates the act with the mechanism), favor grant, disfavor order.

**OrganizationMembershipOffer**:
A pending or resolved invitation or application to join a generic organization. `INVITE` offers are directed at a specific persona (`to_persona`); `APPLICATION` offers are directed at the organization by an applicant (`from_persona`, `to_persona` null). Invites are resolved through the shared offer registry (`accept org` / `decline org`); applications are resolved by an authorized member.
_Avoid_: org invite, join request.

**Active Membership**:
An `OrganizationMembership` whose `left_at` and `exiled_at` are both null. Only active memberships count for permissions, blocks, and public lists. `left_at` records a voluntary departure; `exiled_at` records a forced removal.
_Avoid_: current member, valid membership.

**Rank Tier / Rank Ladder**:
The numeric authority ordering (1 highest, 5 lowest) shared by `OrganizationType` defaults and `OrganizationRank` overrides. Higher authority (lower tier) is required to promote, demote, or expel lower authority.
_Avoid_: rank number, rank value.

**Exiled**:
A membership whose `exiled_at` is set. A new membership is a separate row; exiled history is retained for audit.
_Avoid_: kicked, removed.

**Favor** (`OrganizationMembership.favor`, #4106):
The organization's verdict on a member who is still a member (`MembershipFavor`: `in_favor` / `in_disgrace` / `exiled`), with `favor_note` as the one-line why. A member in disgrace or in exile keeps their name, rank and claim and is counted by every reader of membership; the roster and the sheet's standing entry show the label, nothing for the default. Not the **Exiled** row above (that one is struck off), not **Stature**, not a family's standing (#4060), and not a **Favor token** (currency). Set in the admin for now; an in-play verb is later work (ADR-0327).
_Avoid_: standing (taken), status, banished (that is the house's `in_exile` state).

**Scandal**:
A per-society judgment, never a taxonomy: an act whose archetype dot-product against that society's principles falls below the scandal threshold (#1464). Derived at deed birth from the same vectors reputation uses; what one society finds scandalous another may celebrate.
_Avoid_: scandal type, scandal category, outrage score

**Containment**:
The after-the-act half of concealment (#1464): a check against the crowd size that routes a public scandalous act to a contained Secret instead of society awareness. Rolled with a declared Witness Approach when one was chosen (#1824), else the actor's best social tool. Distinct from act-time concealment (Stealth/magic reducing who witnesses at all).
_Avoid_: cover-up roll (informal), suppression (that's gossip heat)

**Witness Approach**:
One entry of the #1824 capability list — a named tool for dealing with witnesses (intimidation, seduction, manipulation, bribery, household command), each resolving to a seeded CheckType; bribery's attempt also tags the deed with the `bribery` CrimeKind. `witness_approaches_for` is the single eligibility predicate (visibility = selectability).
_Avoid_: containment option, hush method.

**Reach (act)**:
Where knowledge of an act lands at birth — contained (a Secret) or the realm walk's societies — always derived from room privacy + containment + the fame of those involved, never authored per act (ADR-0082). Continental/world are escalation (gemit, common knowledge, legend), never minted.
_Avoid_: stakeholders, audience list

**Gang Turf (GANG_TURF)**:
A `TIERED_PERIOD` `Project` kind — the first of its mode (#1891) — representing a gang organization's ongoing territorial pressure over a period, graded at deadline into a `CheckOutcome` tier by accumulated progress. The tier applies a data-driven reputation delta to the owning gang org via `bump_organization_reputation` (relational channel, not the archetype dot-product). Opened only by a leader-rank member (`OrganizationRank.can_lead_rituals`). "Turf" here is abstract menace/standing, **not** literal map control — a dedicated territory model is deferred (see the #1891 spec follow-ups).
_Avoid_: territory (literal), zone control, gang influence (until the territory model lands).

**House**:
An `Organization` rooted in a kinship `Family` (`Organization.family`, #1884, ADR-0098) — noble, merchant, or crime; the type is the family's, the machinery is one. Never a standalone model.
_Avoid_: House model, family org (ambiguous), dynasty (that's the soul-chain concept).

**House State** (`Organization.house_state`, #3983):
A house's own lifecycle standing (`HouseState`: `standing`/`in_exile`/`extinct`/`gentry`), set by
`set_house_state` — a fact recorded once on the house itself, never inferred from whether its
individual members are personally exiled (`OrganizationMembership.exiled_at`; ADR-0313).
_Avoid_: status (too generic — collides with unrelated status fields elsewhere); standing (bare) as
a loose synonym for reputation/stature — that word is already spoken for (see **Stature** above:
"Named 'Stature' precisely because 'standing' is Reputation's avoid-word"). `HouseState.STANDING`
is a different thing again — the literal enum label for a house's ordinary, non-exiled default
state; don't conflate the three.

**Household** (#3983):
A house's own retainer band — staff/service-placed, never appable — recorded as `Vacancy`
rows at the org's `Household` `OrganizationRank` (minted lazily by `add_household_member`, one
tier below the org's current lowest rank, the first time a household member needs it). A row is
either a **household member** (a person the house has: filled, titled after its holder, written by
`add_household_member`) or an **open position** (a post the house has yet to fill: no holder,
`count_remaining=1`, titled by the job, written by `open_household_position`). A row's `name` is
its KEY — unique per organization, so a ward's carries the ward (`Ward: Marisol`) — while
`household_position_label` gives what the row is CALLED (a ward is plainly a "Ward"; a titled place
is called its title). The two never collapse into one another — an open post mints no `Kinsperson`, because a job is not a person, and
`record_kin` refuses a `position` relation outright to keep that honest. Carries no
`kin_node`/`kin_pool` link and mints no `FamilyMembership`: household stands apart from FAMILY
(`world.roster`'s kinship graph) entirely — a ward or guard belongs to the house's service, not
its bloodline or name (ADR-0311).
_Avoid_: family (that's the kinship-graph concept — `world.roster.AGENT_GLOSSARY.md`); retainer
roster (no separate model exists — a household member IS a `Vacancy` row); household as a loose
synonym for Upbringing (a stale sense from CG vocabulary predating #3983 — see roster glossary's
Upbringing entry); "Ward" as a place — `world.areas.AGENT_GLOSSARY.md`'s Ward entry is a
DIFFERENT concept (`AreaLevel.WARD`, a city subdivision the definer UI calls "district") that
happens to share this word; a house's Ward is a household position, never a location; a phantom
person named after a post (a `Kinsperson` called "Master-at-arms") — that is an **open position**,
a `Vacancy` with nobody in it.

**Recognition (birth)**:
A realm's law deciding whether a newborn belongs to a parent's house — `HouseRecognitionRule` rows applied to public-record parentage edges by `recognize_birth`. The mother's-option case is an explicit human call (`acknowledge_into_family`), never auto-resolved.
_Avoid_: legitimacy check (wedlock is one input, not the concept), auto-enrollment.

**Succession Law**:
Candidate derivation + ordering for a title (`SuccessionLaw`): house default on the org, per-title override (Imperial Tanistry). The ordering rule ranks; `gender_tiebreak` (#4201) breaks a tie in the rule's measure and never outranks it. Runs on the omniscient public record; an empty candidate list is a succession crisis — story fuel, deliberately unresolved.
_Avoid_: heir formula, inheritance rule (that's estates/wills, #1985).

**Claim (on a title)** (`TitleClaim`, #4983; was **Contested Title** on `Title.claimant_org`,
#3983):
A character's, or a house's, claim to rule a `Title`: "I should be the ruler of this barony,
county, duchy, kingdom or empire". Any tier, a seated or a dormant title, several claimants per
title, one row per claimant (`claimant` → `CharacterSheet` or `house` → `Organization`, exactly
one), with `basis` and `since`. `Title.house` stays the incumbent; a claim changes nothing about
who holds the title (ADR-0313, extended by ADR-4983). No service presses a claim into a holder
change yet. The Almanach title page lists every claim as "claimed by X".
_Avoid_: claimable title (that's `Title.is_claimable`, the unrelated unclaimed/Phase-D app-in
concept); contested title (the old one-house name); charter (what a title covers, not who wants
it, see **Chartered fief**); succession crisis (that's `SuccessionLaw`'s empty-candidate-list
case, a different mechanism).

**Chartered fief** (`CharteredFief`, #4983):
A fief a title's charter covers: the lands it is supposed to hold or historically did, one row
per `title` → `fief` pair with a `basis`, independent of who holds the fief today. The
containment tree (`Area.parent`) is the de facto rule; the charter is the historical one. A
title's chartered border is the union of its fiefs' footprints, derived on read
(`chartered_extent`), never drawn. The fief ranks below the title and sits in the same realm
unless the title is an empire. Player-facing copy: **Historical Charter** (the chartered fiefs)
beside **Holdings** (the rungs beneath the title now, grouped **Held** by its house and held by
its **Vassals**, each with its people; #5069 slice 2, which retired "Present Holdings").
_Avoid_: extent, members, contains, claim (a claim is a person's wish to rule, see **Claim**),
de jure (the charter is lore, not law).

**Title station** (`Title.station`, `TitleStation`, #4983):
Whether a title is **seated** (held or open on the live ladder), **titular** (a crown nobody
sits today, kept for its charter and its claims: the Kingdom of Luxen beside the Republic), or
**potential** (a crown nobody has yet worn, an Arvum kingdom that might be). Titular and
potential are the ladder's state words for such a rung; only a seated title below kingdom may be
`is_claimable`, and no kingdom or empire is ever claimable in character creation. Tooling never
restores a dormant crown; staff set the station.
_Avoid_: standing (`DomainHolding.standing`, `HouseState.STANDING`), dormant (fine in prose,
not a value), inactive, defunct.

**Layout** (`houses/layout.py`, #4986):
A realm's shape typed once: one line per kingdom (and its duchies), fields split on `|`,
read by `parse_layout` and planted by `lay_out_realm` after a `preview_layout`. The owner
draws each kingdom's outline; the layout says how the land beneath is split (counts and
ranges, the capital's weight, `seat`, `sworn`, `chartered`, `claimed by`, `titular`,
`potential`, `held`, `lore`, and on a kingdom line `names <culture>`). A layout never draws a
kingdom and never restores a titular crown.
_Avoid_: template, generator (it splits what is drawn), seed (that is the place-name bank).

**Place-name bank** (`NameCultureEntry` rows with `part=PLACE` on the realm's `NameCulture`,
#4986):
The names the layout draws for duchies and counties, without replacement, in a stable
per-run order; empty realm bank under a kingdom line with no `names`, no layout (`LayoutRefused`); dry bank, an undefined rung. A realm's
default bank is its linked cultures; a **regional culture** (no realm link: Vestyr, Norbyria,
Cinderus) is a bank a kingdom line picks with `names` (#4994). The seed is
`world/seeds/place_names.py`.
_Avoid_: name pool (that is the people side of the same culture), toponym list.

**Pledged liege** (`Title.pledged_liege`, #4983):
The crown `Title` a rung's oath goes to when the land would say otherwise: the north Luxen
duchies sworn to the Imperial crown while lying inside Luxen. `assign_holder` swears to it first,
and `rehome_vassals`/`move_rung` never re-home a pledged oath by containment.
_Avoid_: overlord, suzerain, sworn (the `FealtyEdge` itself).

**Fealty**:
The org→org vassal→liege edge (`FealtyEdge`, one liege per vassal, cycle-refused) forming the realm tree. Cascades access to the house's ORG player channel downward (#3299): members of a vassal house reach the liege's channel, and a covert vassal cuts its whole branch (`vassals_of(..., include_covert=False)`).
_Avoid_: allegiance (that's a principle axis), parent org.

**Marriage Pact**:
The alliance bound to a `Union` (`MarriagePact`, senior/junior house) that dies instantly with a spouse (the CK2 rule). Its `PactCommitment` rows are coded and fire mechanically — DOWRY (treasury transfer at signing), SUBSIDY (`OrgObligation`), RESIDENCY (marry-in membership), CRISIS_RESPONSE/CUSTOM (recorded; social). Breach stamps the commitment and stops the machinery; the scandal is staff-authored through Secrets.
_Avoid_: alliance object, treaty, marriage contract (contracts are a different system).

**Domain**:
The land a noble holds: an org-owned decoration on a BARONY or COUNTY `Area` (#5069, ADR-5069-A; a duchy, kingdom or empire is organization with no ground of its own and has none). A barony's is one pip, a holding and its surroundings; a county's is its baronies plus the **hinterland**, whose `population` is the **rural pool**, the people outside every barony. Carries PLACEHOLDER civ stats (population as a base plus `population_rebased_at`, read through `demography.population_now` toward `population_capacity`; prosperity/unrest/defenses), `DomainTerrainCount` rows (the terrain mix of its own pips, cached at every carve), the `DomainHolding` rows of the grid layer that stand on it, a `hall` FK (see **Hall** below), and a `land_shapes` M2M (see **Land Shape** below). Who holds any rung, Domain or not, is `almanach.house_holding_area`.
_Avoid_: province model, land parcel, estate (that's buildings/dwellings); demesne (bare — that's the ladder's aggregate COUNT of held baronies, not this one row, see **Demesne** below); a Domain on a duchy (none exists since #5069).

**Dormant** (`Organization.dormant_since`, #5069):
A house nobody plays: an organization with a family and an income stream whose live members' characters sit under no account that logged in within `DominionConfig.dormancy_window_days`. Stamped by `houses.dormancy.mark_dormant_houses` at the head of the weekly run; cleared by `wake_houses_for(account)` on a login or a roster approval. While dormant its coin stops accruing (income, materials, interest, obligations skip it); its land keeps running by formula. Presence is the test, never actions; pools stay uncapped while anyone plays.
_Avoid_: inactive (the roster's activity states are a different axis, `world.roster.services.activity`), frozen (the land is not), abandoned (that is player-founded land's decay, #5070, not built).

**Capacity** (#5069):
The people a holding's ground can feed: its `DomainTerrainCount` pips times the authored `TerrainCalibration.capacity_per_pip` per terrain, times `DominionConfig.barony_capacity_factor` on a barony. Population moves toward it by formula; nothing ticks. A terrain with no calibration row feeds nobody.
_Avoid_: max population, carrying capacity (fine in prose, not as a field name), pip count as a measure of anything.

**Regional event** (`RegionalEvent`, `RegionalEventKind`, #5069 slice 4, #5080):
A disaster over a region, a blight, a war, a famine: one row over an Area with a start and an end, of an authored kind that names what it takes (a capacity cut, prosperity and unrest deltas) and the crisis an awake house inside gets. While open, every holding beneath reads the cut capacity and its people fall toward it by formula; at close the land is rebased and climbs back. Dormant land is struck and heals the same; only an awake house gets a `DomainCrisis` (`CrisisOrigin.REGIONAL`), the player-facing half. Opened by staff through `almanach_open_regional_event` or the admin; systemic spawners come later and write the same row.
_Avoid_: disaster model, crisis (that is the per-house `DomainCrisis` it may spawn), weather (ambient, not a strike), tick (nothing ticks; the row is the state).

**Almanach de Catenys** (#3983):
The staff feudal-ladder builder + house record: plant/name/batch rungs, edit a house's charter, swear fealty, describe a demesne, add holdings, plan an estate, author kin/household, and publish/unpublish — ten `almanach_*` REGISTRY actions (`actions/definitions/almanach.py`) over the write layer (`world.societies.houses.almanach`) and two shared reads (`almanach_reads.ladder_for_realm`/`document_for_house`), reachable through the staff-only `/api/almanach/` API and the React console at `frontend/src/almanach/`. See `docs/systems/houses.md`'s Almanach de Catenys section.
_Avoid_: house builder (too generic — the CG house creator, Phase D above, is a separate flow); the ladder (that's the shape a rung forms, see **Rung** below — this is the whole tool built on it).

**Rung** (#3983):
See `world.areas.AGENT_GLOSSARY.md`'s Rung entry, the canonical definition — a rung is
fundamentally an `Area`/`AreaLevel` concept. In short: one BARONY-through-EMPIRE step of the
feudal ladder, `plant_rung`'s unit of work (its own `Area`, `Domain`, and `Title`, sharing a seat
chain down to the barony at the bottom).

**Seat** (#3983):
A title's own barony-level `Domain` (`Title.seat_domain`) — the one concrete parcel of land it is
anchored to, always at the bottom of its own seat chain regardless of the title's own tier (ADR-
0310: a kingdom's seat is still a barony, never a kingdom-sized `Area`). Distinct from **Hall**
(the building standing on the seat) and from **Demesne** (how much OTHER land, beyond the seat
itself, a house holds).
_Avoid_: capital (implies a city, not a landed parcel); the title's own Area (a mid-chain title's
own rung `Area` is found by walking UP from the shared seat — the seat itself is always the barony
at the chain's bottom, never the title's own tier's Area).
Never a verb: "seating a house" is not a term (ApostateCD, #4239). The code word is **Holder**.

**Holder** (#1884, #4239):
Who holds a title: the house (`Title.house`, set by `assign_holder`, which also marks the title
unclaimable and writes the fealty edge) and the person in that house's family who holds it in
person (`Title.holder`, set by `set_personal_holder`). A vacant title has neither. "Create Family"
with a holding makes the new house the holder and the chosen person its personal holder in one
stroke.
_Avoid_: seat (the title's seat barony); owner (the domain's `owner_org`, kept in step by
`assign_holder`).

**Hall** (`Domain.hall`, #3983):
A title's own seat building — a `BUILDING`-level `Area` distinct from the demesne `Domain` it
sits on, set by `describe_demesne`. Never the same name as the demesne itself: naming a hall after
its own demesne is refused outright — "the Duchy of Veyrane" is the land, "Veyrane Hall" is the
keep on it (ADR-0310). **Not** `world.roster.AGENT_GLOSSARY.md`'s "the Hall" (the unrelated
PLACEHOLDER-named logged-in home landing surface) — the two share an English word and nothing
else; never conflate them in copy or code comments.
_Avoid_: keep, castle, manor (no canon architectural noun is ruled beyond "hall"); "the Hall" (see
roster glossary — a different concept entirely).

**Land Shape** (`LandShape`, #3983):
The authored catalog of what a demesne's ground looks like (Coast, Reefs, Hills, Volcanic, Marsh,
Forest) — `NaturalKeyMixin` + `CreditedContent`, in `CONTENT_MODELS`, M2M on `Domain.land_shapes`,
picked via `describe_demesne`'s `land_shape_names`.
_Avoid_: terrain type, biome (no mechanical weight — flavor only, unlike e.g. domain crisis types). The world map's per-pip `Terrain` (`world.areas.worldmap`, #4242) is geography, a different thing.

**Demesne** (#3983):
How much land a house directly holds and rules in person — on a ladder row, the COUNT of
BARONY-tier titles a house holds anywhere in its own `Area` subtree, not only the baronies on its
own top chain (a barony seated inside a vassal's own county still counts, Decision 3). An
unclaimed chain-top row's demesne is 1 exactly when its own seat barony is itself still unclaimed.
_Avoid_: domain (bare) — that's the model row itself (`houses.models.Domain`), singular; demesne is
the ladder's aggregate count, not a row; territory (too broad — demesne is specifically directly-
held land, never a vassal house's own land, which the ladder counts separately as its vassal
count, not as demesne).

**Garrison Post** (`DomainGarrisonPost`, #696 gap 5):
One `MilitaryUnit` posted to garrison a `Domain` (one post per unit, a `OneToOneField`). `effective_defenses(domain)` reads `Domain.defenses` plus `garrison_term(domain)`, a seam that returns 0 until the military side computes a real bonus off a domain's posts. `assign_garrison`/`relieve_garrison` gate on `can_administer_domain` and require the unit's `owner_org` to match the domain's.
_Avoid_: garrison unit (the unit is a `MilitaryUnit`; the post is the link row), defense post.

**Development** (`DomainHolding` on a site, #4060 slice 2, ADR-0320):
The physical, income-generating thing a family possesses: a `DomainHolding` standing on the site its `HoldingKind.site_kind` names, LAND (an outdoor room under the domain, occupying `units_required` land units), BUILDING (a `Building` or ship, no units) or ABSTRACT (pre-#4060, no place). A **farm** is a LAND holding whose kind `requires_field`: it sits on agriculture's FIELD feature, grows food there and pays coin here. `level` and `standing` (0-100, 50 neutral) scale the yield; an unsited holding of a sited kind yields nothing until `site_holding` places it.
_Avoid_: business (the character-owned `currency.Business` venture is a different thing), asset (an `NPCAsset` is a person), holding (bare, when the site matters).

**Crime tier** (`CrimeTier`, `crown.crime_tier`, #4061, ADR-0323):
The underworld's rank, derived from what an organization holds: a crew holds an outdoor room, a gang a neighborhood, a crime family a ward; the Criminal Empire is a city's crown. Never authored.
_Avoid_: gang level, criminal title (a title is the noble ladder's), org size.

**Crown** (`Crown`, `CrownBid`, `CrownVote`, `CrimeVoteWeight`; `societies.crown`, #4061, ADR-0323):
A city's recognized Crime King or Queen: a recognition on a crime family, won by a weighted vote of every sheeted underworld character (weight = the highest seat personally held), called by whoever holds a majority of the city's criminal wards, open a real month, tallied at close; a term is three IC years and a later majority may oust. While it stands, every other family in the city is the crown's vassal at the crown rate and the family holds the city's Turf.
_Avoid_: kingpin (the maintainer's ruling: Crime King / Queen), boss of bosses, city turf (that is the consequence, not the recognition).

**Crew slot** (`CrewSlot`, `societies.crew_slots`, #4061):
An authored corner under a gang that a new crew may claim at character creation: its outdoor rooms, open until claimed. The crime ladder's barony: the claim creates the crew's Turf on the rooms and its fealty to the gang, so the gang is the liege and no open-liege choice exists.
_Avoid_: vacancy (that is a seat in an existing organization), turf slot, gang opening.

**Family standing** (#4060 slice 4, ADR-0322):
How a family is doing, 0-100 with 50 neutral: the mean prosperity of the domains its organization owns, else the mean `standing` of the businesses it owns (`DomainHolding.owner_org`), else nothing. Set for a family a player names by the Upbringing answer they picked (`OriginTemplateSlotChoice.family_standing`), read for an established family from its books (`standings_for_families`), shown on the CG family card as a bare bar.
_Avoid_: wealth, influence (that is the CG pricing number on `Family`), reputation (that is others' opinion).

**Levy** (`Levy` + `societies.levies`, #4060 slice 3, ADR-0321):
A controller's cut of every business on the rungs below it: a **tax** (`LevyKind.TAX`, whoever owns the Domain on that rung) or **protection** (`LevyKind.PROTECTION`, whoever holds the Turf there, a crew's corner included). Names the rung and the rate, never the taker, so the take follows control. A business under both pays both; a controller never levies its own holdings; the takes together never exceed the gross. Each pools in its own `LEVY` income stream.
_Avoid_: tithe (that is fealty's obligation between organizations), tribute, rent.

**Material Source** (`HoldingMaterialSource`, #2540 slice 2):
One material-producing row on a `DomainHolding` — `material_category` + `quality` + `source_kind` (`MaterialSourceKind.BULK`/`GEM_MINE`, `world.items.constants`). Replaces the old flat `DomainHolding.mine_quality`/`common_gem_tier` fields so one holding can carry more than one production source, and so a non-gem bulk yield (farm, quarry) shares the exact same shape a gem mine used to hard-code. `GEM_MINE` sources still roll rare finds (`gems.mining.roll_gem_haul`); `BULK` sources produce flat value only. The weekly cycle (`items.materials_production.accrue_holding_materials`) iterates every source a holding carries, crediting the holding's `OrgIncomeStream` per category.
_Avoid_: mine (gem-only, superseded — a Material Source need not be a mine), production slot, yield row.

**House Feed**:
The pull feed of a household's own deeds and revealed scandals (`house_feed_for`, tidings) — the Arx 1 informs replacement. No feed model; query-and-merge like the public feed.
_Avoid_: org informs, house inbox, notifications (it is not push).

**House Claim**:
The CG-only application defining the house behind a set-aside claimable `Title` (#1884 Phase D) — the character enters play as a representative of a house that has always existed. Automated thematic gates at submission, staff review in admin, materialization at CG finalization only. Creating a new house *in play* is a different, future loop.
Materialization shares `world.societies.houses.creator.build_family_org` with the plain (name-path) family builder (#3648): the title path calls it, then additionally seats the title, reassigns the seat domain and holdings, and re-checks the house's ORG player channel (the builder already provisions it, #3299).
A claim on an undefined house *defines* it (writes its lore); it never *founds* one (owner
ruling 2026-11-03; the vocabulary rename is #4982).
_Avoid_: house founding, founding a house (a CG claim never founds anything), ennoblement (future
loop), house application (ambiguous with roster apps).

**Undefined House**:
A house that already exists in the world's history, with centuries behind it, whose lore nobody has
written yet: a vacant, seated, ducal-or-lower `Title` with `is_claimable` set, plus its seat chain.
A player in character creation takes one and defines it; it is never new in character.
_Avoid_: founding a house, new house, vacant house, empty slot, unclaimed house (`unclaimed` is a
ladder rung state, not this).

**Define (a house)**:
What a player in character creation does with an undefined house: writes its lore (name, words,
colors, sigil, history, kin, lands, days of remembrance) and submits it as a House Claim, which staff
review and CG finalization materializes. The house is not new in character, and the player is never
its creator.
_Avoid_: found, found a house, founding, create a house, build a house.

**Definer**:
The player character defining an undefined house in character creation. A word for code and docs
(`DefinerAlmanach`, `definerDraft.ts`, `for_definer`); player-facing copy says "you" and "your house".
Some old spellings stay because they are wire, storage or database names, not words a player reads:
`HouseClaim.founder_relation` and `founder_is_heir` (database columns, mirrored by the API and the
TS types), the ladder's `?for=founder` query value, the browser draft's `almanach-founder-<id>`
localStorage key (renaming it would drop in-progress drafts, ADR-0314), and `MembershipBasis.FOUNDING`
(a roster basis for a family's first member, a different concept).
_Avoid_: founder, founding member (that is `MembershipBasis.FOUNDING`, the roster's basis), claimant.

**Claim Grants** (`claim_grants`, #3983 Plan B, ADR-0315):
Everything a claim on a `Title` seats the house on: the title's own seat chain, top first
(`_require_chain_top`), plus every houseless BARONY lying directly inside one of the chain's own
Areas that isn't itself a member of another chain (a county's own seat barony always stays with
its county, never double-listed). `submit_house_claim`'s land-row gate checks every `ClaimLandDraft`
against this list; `materialize_house_claim` seats the whole thing (`assign_holder` on the chain
top, then again per loose-barony extra).
_Avoid_: the chain (that's `_require_chain_top`'s own narrower list — grants is chain PLUS the
loose extras it swallows); everything beneath (rejected, ADR-0315 — that would swallow a vassal's
own held seat, not just houseless spares).

**Definer Place** (`HouseClaim.founder_relation`/`founder_is_heir`, #3983 Plan B):
Where the CG definer's own already-existing kinsperson node lands in the house's newly-written kin
tree — a `ClaimKinRelation` (HEAD/MOTHER/FATHER/SPOUSE/SIBLING/CHILD/GRANDPARENT/WARD/POSITION),
defaulting to HEAD. `materialize_house_claim` places the definer's node LAST, through the same
`record_kin` engine every definer-written kin row goes through, passing the definer's own node
(`node=definer`) instead of minting a fresh one. `founder_is_heir` is a claim fact only — `Title`
carries no heir field of its own (`SuccessionLaw.chosen_heir` is a different, law-level concept),
so nothing writes it anywhere.
_Avoid_: role (too generic); relation (bare — that's `ClaimKinRelation`, the choice set itself,
not this specific "where the definer goes" field).

**Capital** (`Area.is_capital`, #3983 Plan B):
The realm's one designated CITY-level `Area` (`areas_one_capital_per_realm`, one per realm). The
gate a definer's estate pitch needs (`_validate_kin_and_lands` refuses `estate_name` with "That
realm has no capital yet" when absent) and where `plan_estate` plants the estate `Area`
(`charter_for_realm`'s `capital_name` echoes it to the definer before they write anything).
Distinct from **Seat** above — see that entry's own `_Avoid_` line, which already calls out
"capital" as the wrong word for a title's own barony-level demesne; a realm has exactly one
capital, but every landed title has its own seat.
_Avoid_: seat (see **Seat** above — a title's own demesne, never the realm's one capital city);
capital city (redundant — `is_capital` is always a CITY-level Area by the definer Estate leaf's
own gate, never enforced as a DB constraint on level).

**Claim Tier** (`OriginTemplate.max_claim_tier`, #3983 Plan B):
The highest `TitleTier` an undefined house may sit at for a player whose given
`character_creation.OriginTemplate` (Upbringing) they came from — blank means unbounded. `world.societies.houses.creator
.permitted_tier_rank(template)` converts it to a `TITLE_TIER_RANK` integer ceiling (99 when
unbounded); `_validate_seat_gates` refuses a title outranking it server-side ("Your upbringing
does not reach that seat"), and the Pick a Family overview (`permittedRank` in `almanach/definer/steps.ts`) reads
the same ceiling to leave a land unavailable before the definer ever tries. This field lives on the Upbringing
itself (`character_creation`), not on a `Title` or `HouseTemplate` — a realm's own charter says
what a house of a given seat looks like; the definer's Upbringing says how high they may reach.
_Avoid_: max tier (too generic — this is specifically the Upbringing's own ceiling, not a realm or
template property); rank (bare — that's `TITLE_TIER_RANK`'s own integer scale, the thing this
converts to, not the field itself).

**Vacancy**:
See `world.roster.AGENT_GLOSSARY.md`'s Vacancy entry (#3648), the canonical
definition, which lives there alongside Family Template since both are CG Lineage-step
concepts. In short: a staff-authored opening on a staff-minted family's org
(`societies.Vacancy`), kin or retainer, priced flat plus per-influence, with an
optional standing (uncapped) capacity. See ADR-0273.

**Charter question** (house; was "Aspect (house)" until #4532):
A required, normalized catalog choice on a house template (#2079, ADR-0101): `HouseCharterQuestion` (prompt, min/max picks) + its `HouseCharterOption` catalog, answered at CG by picks alone (never free text; the authored list IS the thematic fence). Picks become permanent `OrganizationFacet` identity facets at materialization. Also the recipe for a culture-specific family fact WITH variants (a house quiddity, #3617): see `docs/systems/family-authoring-recipes.md` Recipe 7.
_Avoid_: trait, flaw, house perk, custom aspect (there is no free-text path).

**Feature (house)**:
A structural cultural fact about houses of a template (#2079): `HouseFeature` (unique slug = stable code anchor) stamped as `OrganizationFeature` at materialization. No player input; orients the definer at CG and anchors future systems (a ledger UI checks slug `black-ledger`). Also the recipe for a FLAT culture-specific family fact (a Letter of Marque, #3617): see `docs/systems/family-authoring-recipes.md` Recipe 7.
_Avoid_: perk, ability, house power (features may be flavor-only), aspect (that's the choice concept).

**Propaganda Campaign** (`PropagandaCampaignTier` / `PropagandaDetails`, #1621):
A funded PROPAGANDA-kind project that converts coin into the sponsor's fame/prestige — the ONLY sanctioned project→renown path (the #1574 resolution: ordinary project contribution never grants prestige). Launched at an authored scale (tier) whose renown config snapshots onto the campaign; instant-completes at threshold (RANSOM pattern) and fires `fire_renown_award` for `Project.owner_persona` exactly once; the sponsor's orgs benefit through the existing membership-inflow stream. Under-funded deadline resolution awards nothing and refunds nothing — the sink keeps what it swallowed. Distinct from the deed-spread "Propaganda" Persuasion form, which amplifies the telling of an EXISTING deed; the campaign *mints* a new award. They compose.
_Avoid_: advertisement, PR campaign, prestige purchase (it is a project, funded like any other), conflating with spread-Propaganda.

**Organization Obligation** (`OrganizationObligation`, #2428):
A personal debt of one `currency.FavorTokenDetails` ("Golden Hare") owed by a `CharacterSheet` (`debtor`) to an `Organization` (`creditor`) — distinct from `currency.OrgObligation`'s org-to-org standing tithe/tax. Starts `OWED` (e.g. an Unbound Prospect's Academy-entrance debt, no Tradition sponsor to cover it) or `SETTLED_BY_SPONSOR` (a sponsor literally spent a Hare on the debtor's behalf at CG finalize — a deed-coin transaction, not an abstract waiver). `settle_obligation` redeems the Hare via the issuing org and flips `OWED` → `SETTLED`, stamping `settled_at`/`settled_by_token`; rows are never deleted, so a settled obligation is permanent history. `has_open_obligation` is the read-only gate other systems (e.g. Academy trainers) check before doing business with a debtor.
_Avoid_: debt (ambiguous with `currency.DebtInstrument`, money debt), fee, IOU.

**Turf** (`Turf` + `turf_services`, #2862; every rung #4060):
Who holds a piece of criminal ground and how hard — one row per site, an outdoor `RoomProfile` (a crew's corner) or an `Area` at NEIGHBORHOOD, WARD or CITY level: `controlling_org` + `grip` (0-100). Renamed from `NeighborhoodTurf` in #4060. `apply_turf_push` owns the arithmetic (own pushes deepen, rival pushes erode, breaking grip flips control to a shallow `FLIP_START_GRIP` hold). Control is consequential: the area's `StatKey.CRIME` cascade modifier tracks grip (guard-encounter pressure scales off it), the area's `CRIME_KICKUP` income streams re-target to the controller, and a push against held ground opens a Gang Retaliation crisis (CRIMINAL_ORG audience) against the pusher. Fed by the gang-turf project machinery (`complete_gang_turf` tier completions × `TURF_PUSH_FACTOR`) and by turf-mission PROJECT reward lines. Gangs are plain `Organization`s of the `gang` `OrganizationType`; an "NPC gang" is one with no player members, not a separate model.
_Avoid_: neighborhood turf (the old name), gang model, faction control (it is org + site + grip, nothing more).

**Territory** (`societies.territory`, #4060, ADR-0319):
The base value of held ground. **Land units** are staff-built outdoor rooms; never buildings or indoor rooms. Two **control kinds** (`ControlKind`): legitimate (a `Domain`, descending from a city's Lord Mayor) and criminal (a `Turf`, ascending from crews); both may hold the same ground and both yield. Land yields at the lowest controlled rung of each kind; higher rungs earn through fealty tithes. Each held rung has one `TERRITORY` income stream recomputed at accrual.
_Avoid_: land value (the number, not the system), turf income (that is the kick-up), tax (a levy, #4060 slice 3).

**Stature (HouseStature)**:
A landed org's deterrence (#3091): TRUE strength (renown of the people who stand with the house + military + economic + one-hop allied net − open-threat drag, recomputed weekly) versus PERCEIVED strength (converges toward truth with lag; jumps on public deaths/pact changes/surfaced crises; spycraft manipulates the gap). Predation targets perceived weakness. Named "Stature" precisely because "standing" is Reputation's avoid-word.
_Avoid_: standing, power level, might score.

**StatureBand**:
Authored qualitative tier (Unassailable … Imperiled) assigned by percentile within a (continent × org-category) cohort; supplies the org page's headline template and the ambient-threat multiplier predation reads.
_Avoid_: stature tier, threat level.

**StatureShift**:
One row of the "why it moved" ledger (death, pact signed/dissolved, crisis opened/resolved, whispers, convergence, band change); the tidings feeds read it.
_Avoid_: stature log, history entry.

**PrestigeRankBand**:
Authored rank-relative benefit tier (#3091, ADR-0210): benefits key on 1-based contextual RANK (declining over the top 100, minimal 101–1000, penalties for negative standing), never raw prestige, and pay through bounded domain prosperity.
_Avoid_: prestige threshold, wealth tier.

**PredatorBand / MenaceStage**:
A named NPC antagonist (#3093, ADR-0211) on the SLOW menace ladder (rumors, lawlessness, robbery, raids, terror — roughly ten weekly crons rumor to raid), advancing only while unanswered; counterplay knocks it down and burns strength. Deliberately a thin dedicated model in `world/predators/`, never an Organization (orgs are the player-holding construct).
_Avoid_: predator org, threat group, mob.

**Affliction**:
A deterrence-blind crisis class (#3093): `DomainCrisisType.ignores_stature` rows whose outbreaks are announced by a week of SIGNS and spread slowly (capped) while unresolved. Stature means nothing to the dead.
_Avoid_: plague event, zombie crisis (content names live in the catalog).

**Grand Display**:
The upward half of the bluffing game (#3093): an event whose catering PROVISION score OR grandeur score clears the bar elevates the host org's PERCEIVED stature, bounded above true by the bluff cap (#2357 added the grandeur input; both scores are independent and can fire on the same completed event). Whispers push down; displays push up.
_Avoid_: propaganda event, fame party.

**Grandeur** (`world/events`):
Event-scoped prestige/wealth investment for once-in-a-lifetime events — royal wedding,
coronation, grand ball (#2357). A catering-shaped sibling of `EventCatering`: hosts spend
real coppers (a `world.currency.services.transfer` sink) across VENUE/ENTERTAINMENT/
FAVORS/DECOR categories (food stays catering's Hospitality lane); at `complete_event` the
spend converts through a sqrt-diminishing-returns curve into the host's "Grandeur" deed —
same `create_solo_deed` + Grand Display pipeline catering uses — plus an additive honoree
cut when the event is linked to a WEDDING or CORONATION `Ceremony` (in addition to, never
instead of, whatever `finish_ceremony` itself awards the honoree). Orthogonal to the
ceremony mechanics — ceremonies handle the rite, grandeur handles the party. No
`is_milestone` flag: for a ceremony-linked event the spend's own cost is the once-in-a-
lifetime gate.
_Avoid_: milestone score, wedding tier, event prestige (that's the broader unbuilt system
grandeur's deed pipeline feeds, not a synonym for it).

**OrgPact / PactKind**:
The signed-paper diplomacy instrument (#2999, ADR-0212) — a sibling of MarriagePact, never a generalization. PactKind rows are LEVERS (allied stature share, income tithe, non-aggression, mutual defense; ADR-0178 payload rule). Proposed by one org's leadership, ratified by the other's; BETRAYAL is a stamped dissolution reason with a permanent prestige cost, auto-flagged by hostile acts between partners.
_Avoid_: treaty model, alliance row, generalized pact.

**Betrothal**:
A promised union (#2999): negotiated CommitmentSpec terms held in draft, a 25% stature preview both ways, broken at a standing cost, and solemnized by the WEDDING ceremony (union + marriage pact + marrying-up prestige in one rite).
_Avoid_: engagement record, pre-marriage.

**Match Dossier**:
The full-information review of a candidate house (#2999 hard requirement): band/perceived/ranks, standing instruments, betrothals, known troubles (covert ones only through the VIEWER org's CrisisIntel), shifts, consort capacity. Readable by any authenticated player — reviewing rivals is the point.
_Avoid_: org report, house profile.

**Nobiliary Particle**:
The realm-signature word between a noble's first and house name ("du", "arn", "za"), keyed per realm × family-type × tier band (`NobiliaryParticle`, #3261 canon). Each realm carries a **born form** (born/founding members) and a **taken-in form** (married, adopted, legitimized, granted — e.g. Luxen `dau`, Ariwn `vosk`). Apostrophe-terminal particles attach unspaced ("D'Regente"). Arx has none by canon — a bare noble name reads as Arx.
_Avoid_: prefix, honorific, surname marker.

**Née Segment**:
The continental birth-family marker in a full formal name — `ne <BirthFamilyName>`, bare, *replacing* the birth family's particle ("Sharlotte ne Regente dau Vaelmont"). Renders only at the full-formal degree and only when a prior family exists.
_Avoid_: maiden name, birth suffix.

**Degree of Address**:
How much of a composed name a persona leads with (`NameDegree`: familiar / common / styled / full formal), a per-Persona preference orthogonal to the **Title Suffix** (`TitleSuffixMode`: none / primary / all held titles). Formal contexts render full formal regardless of preference.
_Avoid_: name length setting, verbosity.

**Tree Name** (#4209):
The form a kin tree's graphic prints, relative to the family whose tree it is (`tree_names_for(people, within=family)`): a person of that family prints the first name alone, plus the née segment when taken in and born elsewhere ("Galleron ne Valeweep"); anyone else prints the common degree ("Bram Ashcombe"); the familyless keep the bare node name. Composed beside the full-formal name over facts fetched once per tree, by the same grammar `full_display_name` uses. Not a Degree of Address: the rule depends on the page, not the person.
_Avoid_: familiar degree, short name (as a stored field), nickname.

**Appeal** (`OrgAppeal`, #3293):
The canonical IC term for a free-text ask lodged with an organization — any character may lodge one, members read and sign onto it, leadership resolves it (`GRANTED`/`DECLINED`) with a written answer, or the petitioner withdraws it. Mirrors `GroupStoryRequest`'s OPEN→resolved shape for a different target (org vs. GM pool). See ADR-0231.
_Avoid_: **petition** — that word is reserved for the unrelated OOC staff-contact ticket (`player_submissions.Petition`); never use it for this IC surface.

**Sign On** (`OrgAppealSignon`):
A member's public show of support for an open Appeal — visible to org members and the petitioner, distinct from resolving it. Recorded as one row per (appeal, member); re-signing on is idempotent, not an error.
_Avoid_: co-sign, endorse (Endorse is a separate scene-pose mechanic).

**can_resolve_appeals**:
The `OrganizationRank` capability flag gating who may grant or decline an Appeal for that organization — independent of `can_manage_ranks`; staff may always resolve regardless of rank.
_Avoid_: appeal permission, resolver flag.

**Day of Remembrance** (`OrganizationObservance`, #4206):
A house's own recurring IC date (month and day, a name, the house's prose), the same shape as a god's feast day. One of the stylings, written by the definer beside the words and sigil (`HouseClaimObservance` on the claim until finalize), edited on the Almanach document, authorable in admin for staff-built houses. Free prose, no catalog, no mechanic on the day.
_Avoid_: house feast day (that is a god's), founding aspect (an aspect is a catalog pick, ADR-0101), holiday (a realm's, #3638).

**Prestige grant** (`DistinctionPrestigeGrant`, #4852, slice 6 of #4813):
A card's starting prestige: a flat `amount`, positive or negative, paid once to the primary persona at character creation's finalize through `award_deed_prestige` (`renown.apply_starting_prestige`). No Legend row and no deed come of it. The story the player writes for it at Final Touches is the pick's notes.
_Avoid_: starting fame (fame is the tier derived from prestige), prestige event (no ledger exists), prestige effect (it is a sidecar, not a `DistinctionEffect`).

**Organization grant** (`DistinctionOrganizationGrant`, #4852):
The membership a card opens: the grant's own organization, or the player's pick at Final Touches from the **organization choices**, seated once at finalize through `join_organization` at the grant's rank or the entry rank.
_Avoid_: card membership, starting org, vacancy (a vacancy is a staff-authored opening on a family's org).

**Organization tie** (`DistinctionOrganizationTie`, #4856):
The tie a card opens at Final Touches, free: with one of the realm's admitting organizations of the card's `org_type` (The Catspaw's gang, Cloistered's temple), the player's pick, either a membership at the entry rank or starting renown at the **Favored floor** (`types.FAVORED_FLOOR`, the Favored tier's lowest value, ruled 2026-11-01). The plan's third shape, "someone inside you can call on", has no ruled row and is not one of the kinds.
_Avoid_: contact (unbuilt), starting reputation seed (that is a Lineage answer's `reputation_seed`), affiliation.

**Admits player characters** (`Organization.admits_player_characters`, #4852):
Staff's mark that a player character may join this organization from character creation. The organizations of a realm with it are the **organization choices** (`character_creation.offers.organization_choices`), listed at Final Touches for a card with an open organization grant; a covert organization may carry it, and the list is shown to its own player only.
_Avoid_: joinable, open organization (covert ones admit too), public organization.

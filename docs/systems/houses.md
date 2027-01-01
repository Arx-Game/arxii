# Houses (#1884)

Noble/merchant/crime houses as first-class play. A house **is** an
`Organization` (`family` FK → `roster.Family`; ADR-0098) sitting on the kinship
graph (#2062): recognition and succession are derivations over public-record
parentage, fealty is an org→org tree, domains feed the existing
streams→treasury spine, and marriage pacts fire coded commitments. Lives in
`world/societies/houses/` (submodule of societies).

## Models (`world/societies/houses/models.py`)

- **`NobiliaryParticle`**: realm x `kind` (FK `roster.FamilyKind`, #3617) x tier-band, to born/taken-in
  particle pair (#3261, canon vocabulary ratified 2026-08-17 and seeded by realm
  theme in `world/seeds/houses.py`). `tier_floor` (blank = default band) bands a
  realm's particles by the house's highest held title — Luxen wears `du` at
  duchy+ and attached `D'` below (apostrophe-terminal particles join unspaced:
  "Sybel D'Regente"); `taken_in_particle` is worn by every non-born member
  (married/adopted/legitimized/granted; born + founding wear the born form).
  Arx has no rows by canon — bare names are its signature. Full formal names
  carry the continental née segment `ne <BirthFamilyName>` (bare — it REPLACES
  the birth particle): "Sharlotte ne Regente dau Vaelmont". Degrees of address
  (`NameDegree`: familiar/common/styled/full-formal) and the orthogonal title
  suffix (`TitleSuffixMode`: none/primary/all) are per-`Persona` preferences;
  `Title` rows carry authorable holder styles (King/Queen/Monarch, tier-default
  PLACEHOLDER via `DEFAULT_TIER_STYLES`).
- **`HouseRecognitionRule`** — a realm's birth-recognition law
  (`MATRILINEAL_AUTO_WEDLOCK`, `MOTHER_OPTION_OUT_OF_WEDLOCK`,
  `CONSORT_CHILDREN_ENNOBLED`, `PATRILINEAL_AUTO_WEDLOCK`).
- **`FealtyEdge`** — vassal (OneToOne) → liege; the realm tree.
- **`SuccessionLaw`** ("Government" in the admin, #6197) — `name` is the kind of rule (a
  theocracy, a regency council), `description` says how its titles pass, and `derivation`
  says what the game works out: `BLOOD` names an heir, `VOTE` lists the family members who
  can stand, `STORY` names nobody. Three settings matter only to `BLOOD`: `ordering_rule`
  (`ELDEST`, `MOST_POWERFUL_GIFTED`), `gender_tiebreak` (none, daughters first, sons first,
  only women) and `require_wedlock`. Under `MOST_POWERFUL_GIFTED` a gender preference gives
  way only to a whole power tier (`power_tier_for_level`): a level 11 son comes before a
  level 6 daughter, a level 10 son does not.
  House default on `Organization.default_succession_law`, copied from its `HouseTemplate`;
  a title's own government on `Title.succession_law`. **Authored content (#2875):**
  carries `NaturalKeyMixin` (`name`) + `CreditedContent` and is registered in
  `CONTENT_MODELS`; the lore repo owns the realm succession vocabulary.
- **`Title`** — first-class: name, tier (`TitleTier`:
  empire/kingdom/duchy/march/county/barony — #3091's six-step ladder), realm,
  house, holder (→ `Kinsperson`), seat domain, `is_claimable` (Phase D slots),
  authorable holder styles (`holder_style_male/female/neutral`, #3261),
  `station` (`TitleStation`: seated/titular/potential, #4983 — a titular title is
  a crown nobody sits today, a potential one a crown nobody has yet worn; only a
  seated title below kingdom may be `is_claimable`, enforced by `Title.clean`) and
  `pledged_liege` (FK → a crown `Title`; the crown a rung's oath goes to when
  land would say otherwise, read first by `assign_holder`).
- **`CharteredFief`** (#4983) — `title` → `fief`: the fiefs a title's charter
  covers, its historical holdings, independent of who holds them today; the
  fief's rank is below the title's and in the same realm unless the title is an
  empire. The charter's border on the map is the union of its fiefs' footprints,
  derived on read (`chartered_extent`), never drawn.
- **`TitleClaim`** (#4983) — a person's claim to rule a title, at any tier, on a seated or a
  dormant title, several per title: `claimant` (→ `Kinsperson`, so no character sheet is
  needed, #6197), `basis`, `since`. A claim on a kingdom or an empire is public on the realm
  page.
  A claim changes nothing about who holds the title.
- **`Domain`** - the land a noble holds, decorating an `Area` (OneToOne PK): owner
  org, `hall` (the seat's own BUILDING-level Area — never a repeat of the demesne's
  own name, #3983), `land_shapes` M2M (`LandShape`, below), + PLACEHOLDER civ stats
  (population/prosperity/unrest/defenses). **Since #5069 (ADR-5069-A) a Domain exists
  only at BARONY and COUNTY:** a barony is one pip, a holding and its surroundings; a
  county is its baronies plus a hinterland whose `population` is the rural pool, the
  people outside every barony. A duchy, kingdom or empire is its counties, duchies or
  kingdoms, organization with no ground of its own: `plant_rung` makes no Domain for
  those chain Areas, their prose lives on their `Area.description`, and
  `almanach.house_holding_area(area)` answers who holds any rung (a Domain's owner
  where land has one, the `Title` standing on the area above county). **Population is
  a formula, not a tick:** `population` is the base as of `population_rebased_at`;
  `demography.population_now(domain, at=)` moves it toward `population_capacity` by
  the in-character months the clock ran since (`game_clock.services.get_ic_elapsed`, so a
  pause or a change of date adds none; `DominionConfig.population_rate_pct_per_month`
  of the remaining gap each month, in either direction); a read never writes, and a
  write is a rebase (`demography.rebase_population`, a staff edit of `population` in
  the admin, layout). Capacity is terrain: `DomainTerrainCount` (one row per
  terrain the holding's own footprint pips are, written by
  `demography.refresh_terrain_counts(area)` from every carve and layout, never read
  back from the forty-thousand-pip terrain table) times the authored
  `TerrainCalibration.capacity_per_pip`, times `DominionConfig.barony_capacity_factor`
  on a barony; a terrain with no calibration row feeds nobody. The Domain admin's
  "Recount terrain and capacity" action and the Terrain calibration admin's
  "Recount every holding" rewrite the cache after a calibration change.
- **`DominionConfig`** (#5069) - singleton of the noble layer's dials:
  `population_rate_pct_per_month`, `coppers_per_head` (a Domain's TERRITORY gross is
  `population_now` times this times `income_multiplier`; ADR-0319 amended, a Turf still
  pays by rooms), `barony_capacity_factor`. Config values never gate.
- **`TerrainCalibration`** (#5069) - authored, one row per `Terrain` (natural key
  `terrain`, `CreditedContent`, in `CONTENT_MODELS`): `capacity_per_pip`,
  `prosperity_modifier`. **`DomainTerrainCount`** - the cache above.
- **`RegionalEventKind`** / **`RegionalEvent`** (#5069 slice 4, #5080) - a disaster over a
  region is one row the formula and the map both read. The kind is authored (natural key
  `name`, `CreditedContent`, in `CONTENT_MODELS`): `capacity_cut_pct`, `prosperity_delta`,
  `unrest_delta`, a nullable `crisis_type` (the `DomainCrisisType` an awake house inside
  gets). The event is play state: `kind`, `area`, `severity_pct` (scales the cut),
  `started_at`, `ended_at` (null = open), `opened_by`, a staff-only `note`.
  `houses.regional_events.open_regional_event(kind=, area=, severity_pct=, note=,
  opened_by=, now=)` rebases every Domain in the area's subtree to the moment (the cut
  starts from today's people), lands the deltas, writes the row, and opens one
  `DomainCrisis` (`CrisisOrigin.REGIONAL`, the kind's type) per awake house on its highest
  holding inside; a dormant or unclaimed holding takes the ambient hit silently.
  `populations_now` multiplies capacity by `active_capacity_multipliers()` (the product of
  `1 - cut * severity` over the open events whose area contains the Domain's), so every
  reader sees the cut while the row is open. `close_regional_event(event)` rebases to the
  hurt figure, reverses the deltas and sets `ended_at`; the people climb back by formula.
  Writes are bounded by the footprint, twice per event. Systemic spawners come later and
  write the same row.
- **`LandShape`** (#3983) — authored catalog of a demesne's ground (Coast,
  Reefs, Hills, Volcanic, Marsh, Forest). `NaturalKeyMixin` (`name`) +
  `CreditedContent`, registered in `CONTENT_MODELS`; see the Almanach de
  Catenys section below.
- **`DomainGarrisonPost`** (#696 gap 5) - one `MilitaryUnit` posted to garrison a
  domain (`OneToOneField` on `unit`: a unit garrisons at most one domain at a
  time). `houses.services.effective_defenses(domain)` reads `Domain.defenses`
  plus `garrison_term(domain)`, a seam that returns 0 until TehomCD's military
  side computes a real garrison bonus, no combat math lands here.
  `assign_garrison`/`relieve_garrison` (gated by `can_administer_domain`, unit's
  `owner_org` must match the domain's) are the in-play entry points, wired to
  `AssignGarrisonAction`/`RelieveGarrisonAction`.
- **`HoldingKind`** / **`DomainHolding`** — authored holding vocabulary; each
  holding materializes an `OrgIncomeStream` (OneToOne) so collection, graft,
  and settlement reuse the audited currency pipeline unchanged. `HoldingKind`
  carries `NaturalKeyMixin` (`name`) + `CreditedContent` and is registered in
  `CONTENT_MODELS` (#2875); `DomainHolding` (the per-domain instance row)
  stays play state, not content. **Since #4060 slice 2 a holding is a
  development, the physical income-generating thing a family possesses
  (ADR-0320):** `HoldingKind.site_kind` (`HoldingSiteKind`: ABSTRACT for the
  pre-#4060 shape, LAND, BUILDING), `units_required` (land units a LAND kind
  occupies) and `requires_field` (a farm); `DomainHolding.room_profile` /
  `building` / `field` (the site), `level` and `standing` (0-100, 50 neutral),
  `is_sited`, `units`, `yield_multiplier`. `add_holding(domain=, kind=, name=,
  room_profile=, building=, field=, unsited=)` validates the site *before*
  writing (`_validate_site`: a farm needs a FIELD feature under the domain and
  takes its room; LAND needs an outdoor room under the domain and free land
  units; BUILDING needs a Building under the domain and takes no units) and
  numbers a repeated kind's stream name; `site_holding(holding, ...)` places one
  created `unsited=True` (a template's holdings at a house claim, the seeds). An
  unsited holding of a sited kind yields nothing until placed. Accrual scales the
  kind's `base_gross` by the domain's prosperity, the edict, and `level ×
  standing / 50`; a sited LAND holding's units come out of the domain's base
  territory yield (`territory.free_units`). One farm, not two: the seeded
  "Farmland PLACEHOLDER" kind is a farm (`requires_field`, data migration 0164)
  and agriculture's FIELD feature is its food half. Actions
  (`add_domain_holding`, `almanach_add_holding`) take `room_id` / `building_id` /
  `field_id` and resolve them through `resolve_holding_site`. **A business on
  someone else's land (#4060 slice 4, ADR-0322):** `DomainHolding.owner_org`
  (blank = the domain's owner) names the organization the holding pays when it
  is not the landholder, a commoner family's tavern in the Lord Mayor's city;
  `add_holding(owner_org=, standing=)`, `DomainHolding.owner`. `build_family_org(
  home_domain=, standing=)` materializes a landless family's template holdings
  there at CG; `standings_for_families` / `family_standing` read how a family is
  doing (its domains' mean prosperity, else its businesses' mean standing).
  **`HouseTemplate.founds_a_crew` (#4061):** the template names a crew that claims a
  `societies.CrewSlot` at CG; `build_family_org(crew_slot=)` claims it and swears to the
  slot's gang instead of the template's liege.
- **`DomainImprovementDetails`** — per-kind details for `DOMAIN_IMPROVEMENT`
  projects.
- **`DomainCrisisType`** / **`DomainCrisisTypeOption`** (#2238) — the authored
  crisis catalog: resolution is per-type (PAY / MISSION / WAIT option rows, no
  JSON); `automated` types feed the system spawners with `spawn_weight`.
- **`DomainCrisis`** (#2238) — opened by improvement failure, unrest boil-over,
  or staff (`origin`). While open it holds the domain in a damaged-but-stable
  state (`income_factor` scales `Domain.income_multiplier` by severity — never
  compounds). The administrator's judgment call (`choose_crisis_option`,
  gated by `can_administer_domain`) pays it off (treasury debit), commits to a
  mission, or consciously rides it out — only a *chosen* WAIT ever rolls
  weekly self-resolve/worsen (`crisis_wait_tick`; AFK-safe by design). An
  AUTOMATED-origin crisis whose type has exactly one MISSION option pre-commits
  at creation. Mission completion resolves the source crisis
  (`resolve_crisis_for_mission`, wired into missions' terminal seam). Open
  crises surface on the house feed (`kind="crisis"`) and the org page's house
  block (`open_crises` with computed option costs). Lifecycle services live in
  `world/societies/houses/crisis_services.py`.
- **`MarriagePact`** — OneToOne → `roster.Union`; senior/junior house;
  dissolved with reason (DEATH/ANNULMENT/BREACH). **`PactCommitment`** — coded
  kind (DOWRY/SUBSIDY/CRISIS_RESPONSE/RESIDENCY/CUSTOM), amount/percent,
  optional `OrgObligation`, `breached_at`.

## Services (`world/societies/houses/services.py`)

`full_display_name(person, degree=, title_suffix=)` (the universal name
renderer, #3261 — canon grammar `[style] First [ne Birth] [particle Family][,
titles]`; particle band via `resolve_particle` + `house_tier_rank`, both
sharing `_band_row` with `particles_for_families` - the list-endpoint batch
that resolves a whole page's born/taken-in pair in three flat queries,
#3654),
`name_alias_forms` / `sync_name_aliases` (derived-name Evennia aliases under
the `derived_name` category so every degree form matches in telnet — called
explicitly from `add_membership`/`end_membership` primary writes and CG
finalize, never signals), `recognize_birth` (realm rules over
public-record edges; mother's-option returns None — `acknowledge_into_family`
is the explicit seam for a house recognizing someone after the fact; no staff
control calls it since #5114), `derive_succession_candidates` (the heir first: the
ruler's children of the title's family, else the spouse; where only women inherit, the
family's other women come before the spouse; read by the staff title page as "heir", and it seats nobody; with `viewer=None` it gives the heir the public record gives, for the realm page), `almanach_pages.crowns_of` (a realm's kingdoms and empires for
the public realm page at `GET /api/realms/<slug>/crowns/`: ruler, government, charter and
claims, naming no unpublished or covert house), `pass_title`, `swear_fealty` (cycle-refusing) and `release_fealty` (the one seam that removes an edge, taking its tithe with it; the admin's fealty page uses it, #4064)
/ `vassals_of` / `liege_chain_of`, `sign_marriage_pact` (executes DOWRY
transfer, SUBSIDY → `OrgObligation`, RESIDENCY → `MARRIED_IN` membership),
`dissolve_pact`, `handle_death_for_pacts` (call seam for the death flow — the
CK2 instant-death rule), `breach_commitment` (stops machinery; scandal fires
through the normal Secrets → tidings channel, staff-authored),
`create_domain` / `add_holding`, `start_domain_improvement` /
`complete_domain_improvement` (projects framework; kind handler registered in
societies `apps.ready()`). `register_gifted_power_rater` is the
MOST_POWERFUL_GIFTED plug. `HousesServiceError.user_message` on refusals.

## Running a domain in play

`can_administer_domain(persona, domain)` decides who may run a domain: a leader
(`is_org_leader`, a rank with `can_manage_ranks`) of the owning organization, or
the holder of its `domain-steward` office. The actions are in
`actions/definitions/domains.py`, and telnet (`CmdDomain`, `domain <verb>`)
reaches all but the garrison actions. `holding`, `improve`, `transfer`, `offices` and `stature` use the
rule above. `appoint` and `vacate` require a leader, so a steward cannot hand the
office on. The garrison actions use the rule above.

## Crises and opportunities (#2238, #2837, ADR-0177)

A `DomainCrisis` hangs on a domain or on an organization, never both, and
`crisis_services.open_crisis` is its only creation path.

- A crisis type has a `valence` (threat or opportunity) and an `audience`
  (domain, organization, or criminal organization). An organization counts as
  criminal when it is covert or has an active crime kick-up stream.
- A target holds at most one open crisis of each valence.
- A crisis that staff did not open stays covert for `COVERT_WINDOW_DAYS`. Another
  organization sees it early only through `CrisisIntel`, which spying grants.
  `org_knows_of` is the visibility test, and a covert threat takes no income yet.
- `crisis_generation_tick` (weekly) spawns ambient threats and opportunities per
  domain, and per organization that has an active income stream or is covert. The
  target's stature band scales the threat chance.
- The administrator picks an option with `choose_crisis_option`, on the web
  through `POST /api/societies/organizations/{id}/crisis-option/`. A MISSION
  option mints the mission for the chooser's character.
- An opportunity expires after `OPPORTUNITY_LIFETIME_DAYS`, chosen or not.
- Only a spy's exploit pays through `apply_crisis_boon`; choosing an option pays no boon. The
  owning house gains prosperity when it exploits its own domain's opportunity, and any other
  exploit pays coppers into the acting organization's treasury.
- An open threat on an organization cuts its stream income
  (`org_crisis_income_factor`). A threat on a domain cuts `income_multiplier`.

Spies can reveal schemes, change a crisis's severity, or exploit it
([tasking.md](tasking.md)). The `crisis_types` seed cluster holds the catalog.

## Prosperity and unrest (#2238)

- Prosperity scales income: `Domain.income_multiplier` is prosperity divided by
  `DOMAIN_PROSPERITY_BASELINE` (50), so a domain at 0 earns nothing.
- The weekly food tick (`domain_consumption_tick`, see
  [agriculture.md](agriculture.md)) raises unrest and lowers prosperity after a
  shortage. A fed week eases unrest toward 0 and lifts prosperity back up toward
  the equilibrium.
- The same tick then rolls `maybe_open_unrest_crisis`, which can open a crisis
  when unrest is above its threshold and none is open.
- Unrest also takes a share of each food collection.

## Domain edicts (#2842, ADR-0178)

An `EdictKind` carries a stance and a payload: an income percentage, a weekly
unrest change, and a weekly upkeep cost. `proclamations.enact_edict` requires
domain authority, proclaims the stance (see
[societies.md](societies.md#proclamations)), and leaves one active `DomainEdict`
per domain. A new edict replaces the old one. The income percentage applies at
stream accrual and `edict_weekly_tick` applies the unrest and upkeep. A treasury
that cannot pay skips the upkeep and keeps the edict. `revoke_edict` rescinds the
active edict, but no action or endpoint exposes it.

## Surfaces

- **REST:** `OrganizationSerializer.house` block (family, liege, vassals,
  titles, domains, `house_state` and `demesne` — the count of baronies the
  house holds, the Almanach document's own rule via
  `almanach_reads.demesne_count` over the titles the payload already has, so
  an org page needs no second reader; null for non-family orgs) +
  `/api/societies/organizations/{id}/feed/` (house feed).
- **House feed:** `world/tidings/services.house_feed_for(org)` — member deeds +
  revealed scandals, query-and-merge, no feed model (replaces Arx 1 informs).
- **Web:** `/orgs/:id` renders the house block + House Tidings (extends the
  #1446 stub OrgPage). (#4209) The house block carries `family_id` beside
  `family_name`, and "House of X" links to the family page `/families/:id`,
  the public face of the house's people (see `kinship.md`); the realm hub's
  `OrganizationShopWindow` carries the same `family_id` (null for an org
  that is not a house) and links a house there rather than to the
  members-only org page.
- **Telnet:** `sheet/house` (house, particle name, fealty chain, titles,
  tidings).
- **Channel:** the house's ORG player channel (#3299,
  `world.channels.services.provision_org_channel`), made when the org is built
  (`build_family_org`) and re-checked on claim materialization and
  `publish_house`. Access is derived live: accounts currently playing an active
  member of the house or of a non-covert vassal (`vassals_of(...,
  include_covert=False)`, a covert vassal's whole branch cut). The Evennia
  `house_<pk>` channel and `sync_house_channel` are retired.
- **Seeds:** cluster `houses` (rides `kinship`) — the demo house made a landed
  peer: org, recognition rules, succession law, crown fealty, ducal title,
  domain + farmland holding; plus `seed_nobiliary_particles()` upserting the
  canon particle table onto every authored realm by theme (#3261 — Arx
  deliberately gets none). **Definer demo ladder** (#3983 Plan B Task 7,
  `_seed_demo_definer_ladder`): a Kingdom-tier rung the demo house holds
  (`plant_rung(tier=KINGDOM, held_by=house)` — the pre-existing ducal title
  above predates `plant_rung` and has no Area chain of its own to hang a
  vassal duchy off), then one unclaimed duchy chain under it, one undefined
  loose barony inside the duchy's own county (`batch_unclaimed`), and one
  unclaimed county with its own seat barony sitting directly under the duchy
  — so `GET .../ladder/?for=founder` lists a claimable duchy under a
  published liege (see ADR-0315 for what `claim_grants` on it swallows).
  `_ensure_demo_capital` marks (or plants) a CITY-level `Area` as the realm's
  `is_capital` row, since the definer Estate leaf gates on one existing.
- **The style before a name:** `name_prefix` decides it for every surface: the highest held
  title, then the title of the creation Beginning (`Beginnings.title_for`), then Lord or Lady
  for a member of a family with a nobiliary particle. Arx has no particles, so an Arx family
  gives no courtesy. The character sheet's heading and the creation review read it
  (`name_prefix_for_sheet`, `compose_fullname(prefix=)`); poses and room lists use the bare name.
- **Persona/web (#3261):** `PersonaSerializer.display_name` renders the
  particled name at the persona's preferred degree (non-primary faces stay
  bare — a mask never leaks the née segment); `POST
  /api/scenes/personas/{id}/set-name-display/` writes the degree/title-suffix
  preferences; `FamilySerializer` ships `born_particle`/`taken_in_particle`
  for the CG live preview (`FamilyNamePreview` in `LineageStage`).

## House creator (Phase D)

CG-only (Apostate ruling): a claim defines the house *retroactively* — the
character has always been its representative. Creating a brand-new house in
play (ennoblement, new lands) is a separate future loop.

Vocabulary (#4982, owner ruling 2026-11-03): a player in CG never founds a house. They
take an **undefined house**, one with centuries of history, and **define** it by writing its lore;
the player character doing so is the **definer**. The old word survives only in wire, storage and
database names: `HouseClaim.founder_relation` and `founder_is_heir`, the ladder's `?for=founder`
query value and the browser draft's `almanach-founder-<id>` localStorage key. See the societies
glossary's Undefined House, Define (a house) and Definer entries.

`SuccessionLaw`, `HoldingKind`, `HouseTemplate` and `HouseFeature` all joined
`CONTENT_MODELS` in #2875 (same shape as `HouseCharterQuestion`/
`HouseCharterOption` below). `world/seeds/houses.py`'s `seed_houses_demo()` and
`_seed_house_creator()` look all four up via `authored_or_sample()` rather
than inventing them with `get_or_create()` (#2875 Task 2), mirroring the
#2868 aspect-catalog migration referenced above: a real content universe's
rows win and the PLACEHOLDER rows only appear under
`ARXII_SEED_SAMPLE_CONTENT`. The Crown organization and its Society (plain
seeder-owned config, neither in `CONTENT_MODELS`) moved to
`world.seeds.config_prerequisites._house_charter_anchors`
(`world.seeds.houses._ensure_house_charter_anchors`), run before the content
load so a content-repo `HouseTemplate`/`SuccessionLaw` row can FK them by
name (ADR-0171); `seed_houses_demo()` calls the same helper again once
"Arx" is available, the self-healing gameplay-call-site pattern ADR-0171
describes.

- **`HouseTemplate`**: realm recipe, name-pattern regex (the realm's naming
  conventions as an automated gate), `kind` (FK `roster.FamilyKind`, #3617; the
  kind the new family gets), per-axis principle ranges, society, liege,
  succession law, holdings package, `starting_kin_slots`. **Authored content
  (#2875):** carries `NaturalKeyMixin` (`name`) + `CreditedContent` and is
  registered in `CONTENT_MODELS`; a realm's charter recipe is the lore repo's
  to write.
- **`HouseClaim`** — rides the `CharacterDraft` (dies with it); automated
  thematic gates run at `submit_house_claim` (claimable title, realm match, a title no other
  live application holds (#6162, "Held lands" below), name pattern + collision, backstory
  present, principle ranges); staff approve/reject in **Django admin**
  (`HouseClaimAdmin` actions).
- **Materialization at CG finalization** (`materialize_house_claim`, called
  from `_found_defined_house` before the kinship bind): Family + org (+rank
  ladder, principle overrides) + fealty to the **containment liege** (the
  holder of the nearest HELD rung above the claimed title, `liege_for_title`;
  `HouseTemplate.liege` is the fallback only when no ancestor is held or the
  title is landless — the Liege rule, #3983) + the whole
  claimed seat chain (plus any loose baronies it swallows, `claim_grants` —
  #3983 Plan B, see "Definer claims" below) seated via `assign_holder` + the
  definer-written kin tree placed relative to the head of house + the
  definer's own node placed by `HouseClaim.founder_relation` + the holdings
  package materialized on the seat domain + a `KinSlotPool` for future kin
  app-ins + an optional estate (`plan_estate`, under the realm's capital
  Area) + the house's ORG player channel (#3299). Approval alone creates nothing — an abandoned
  application leaves no ghost house.
- **A claim is the draft's family until the house exists (#5773).** On the claimed path, with
  no family picked, `CharacterDraft.defined_house()` is the pending or approved claim. Lineage
  counts it as the family, and the surname, the waiting sheet, the staff summary and the
  finished character's name read `CharacterDraft.defined_family_name()`. A refused claim counts for nothing and the
  stage asks for another family; so does a claim whose name another family has taken since.
  `creator.validate_claim_fits_draft` (vacant seat, the route's rank, realm, kind of family) runs
  when the claim is filed and again on Lineage, since the player may change the beginning and
  staff may seat the title in between. The house is reviewed before the character:
  `finalize_character` refuses while the claim is pending (`HouseClaimPendingError`) or cannot
  be built (`creator.validate_claim_can_be_built`: a land name taken since, no head of house, no
  marriage kind; `HouseNotBuiltError`), before its first write, and staff read why. The answers
  about the character's own family are written again once the house stands. A claim the player left for another
  family or path is not built. A GM cannot finalize such a draft for a table, because that
  path has no staff review.
- **The seat the page offers is one the server takes (#5773).** The Definer Almanach lists the
  realm of the starting area only. An area with no realm keeps the "Change realm" list, because
  the server takes a house in any realm there. `canClaim` (`almanach/definer/steps.ts`) marks a
  vacant chain top "Available" on the Pick a Family overview (#6163) when it is within the route's
  rank and of a kind of family the route offers, and "Customize" takes it.
  When the seat on the browser's draft is no longer one of those, the page opens at the overview.
  "Pick a Family" in the contents goes back to it at any time. What was written stays through a
  change of seat; lands, picks and principles that the new charter does not take are not filed.
- **`build_family_org` is the shared builder (#3648).** `materialize_house_claim`
  no longer assembles Family + org + rank ladder + facets + features + fealty
  itself; it calls `world.societies.houses.creator.build_family_org(template, name,
  *, description, facet_picks, served_house, created_by, origin_realm, influence)`
  for that package, then does what only the title path needs: seat the title
  (FOUNDING membership), reassign the seat domain and materialize the holdings
  package, and re-check the house's ORG channel (`provision_org_channel`, #3299). The
  builder itself provisions that channel, so the CG name path (below, and
  `character_creation.services._materialize_named_family`), which calls the same
  builder with `influence=0` and no title, domain or review, gets one too; see
  ADR-0273.
- **Surfaces:** `/api/character-creation/house-titles/` (claimable titles +
  templates), `GET/POST /api/character-creation/drafts/{id}/house-claim/`;
  the CG Lineage stage shows the "Define a House" panel to familyless
  drafts. Seeds: a set-aside claimable barony + charter template ride the
  `houses` cluster.

## Authoring a realm's charter (#2875, #3648)

A **charter** is a realm's recipe for the houses CG can define on its claimable
titles: one **Family Template** row (model class stays `HouseTemplate`, #3648,
generalized past nobles) plus the four catalogs it draws on.

- **What a charter holds:** the Family Template itself (name, name-pattern regex,
  principle ranges, `starting_kin_slots`, required `org_type`), its
  `default_succession_law` (a `SuccessionLaw` row, now nullable: only a title-path
  template needs one), its `holdings` (a set of `HoldingKind` rows materialized on
  the seat domain when the house is defined, title path only), its `features` (a set of
  `HouseFeature` rows stamping structural cultural facts on every house of this
  template, no player input), and its `charter_questions` (a set of
  `HouseCharterQuestion` rows, each with its own `HouseCharterOption` catalog,
  the required choices a definer answers at CG).
- **`org_type`** (FK `OrganizationType`, required, #3648): the organization type a
  family of this template gets. Exports by the type's natural key and resolves on
  load against the prerequisite anchors, which now include `commoner_family`
  alongside `noble_family` (below): a Caretaker-style template resolves on a fresh
  database the same way a noble one does.
- **`served_house_choices`** (M2M `Organization`, blank, #3648): the staff houses a
  family on this template may declare it served (blank = the question is not
  offered). Names installation-specific orgs, so unlike the rest of the charter it
  is installation state, not corpus: it is listed in
  `EXPORT_FIELD_EXCLUSIONS["societies.housetemplate"]` and never reaches the
  content repo, the same shape as `npcrole.faction_affiliation`.
- **Where it is authored:** all five models carry `NaturalKeyMixin` and
  `CreditedContent` and sit in `CONTENT_MODELS`, so a charter is written the
  same way as every other piece of authored content post-ADR-0238: in the
  database, through Django admin or the Authoring Workbench
  (`web/admin/authoring`), never through content-repo branches and PRs. There
  is no fixture to hand-edit and no load path to run against a populated
  database. `SuccessionLaw.description` is the writer's field on the
  succession row (how the law shapes inheritance, in prose) - all five
  models now have a registered `ModelAdmin`, so the Workbench's change link
  and backlog queue reach every one of them.
- **Code prerequisites, not authored rows:** a Family Template FKs a `society` and,
  when a title path needs one, a `liege` organization (nullable since #3648, a
  Caretaker-style template sets neither), and neither is something the charter
  author creates. Both are seeded ahead of any content load by
  `world.seeds.config_prerequisites._house_charter_anchors`
  (`world.seeds.houses._ensure_house_charter_anchors`), named by
  `CROWN_ORG_NAME`/`SOCIETY_NAME` in `world/seeds/houses.py`. A charter
  author picks the realm's existing Crown organization and Society by name;
  they do not author new ones as part of the charter.
- **Defining a house copies the charter, it does not reference it live:** CG
  finalization's `materialize_house_claim` reads the approved `HouseClaim`'s
  template and stamps a one-time copy into play state: a `Family`, an
  `Organization` sworn to the template's `liege`, `OrganizationFeature` rows
  for each template feature, `OrganizationFacet` rows for the definer's
  picks, and the template's `holdings` package materialized on the title's
  seat `Domain`. Editing the `HouseTemplate` after a house has been defined from it
  never changes that house; it only changes what the next definer sees.
- **Vacancies (#3648, ADR-0273):** `societies.Vacancy` is an opening on an already-
  materialized family's org, not part of the charter itself: it belongs to one
  staff-minted family, not to the Family Template every family of that type shares.
  Fields: `organization` (the family's org), `name`, `description`, `importance` /
  `presumed_importance` (the two authored axes), `cg_point_cost` /
  `cost_per_influence` (priced via `cost_for(influence)`, ADR-0269 extended by
  ADR-0273), `rank` (nullable; blank = the org's base rank), `kin_pool` / `kin_node`
  (at most one; set = a **kin** Vacancy, `basis == "kin"`; neither set = a
  **retainer** Vacancy), `count_remaining` (blank = a standing vacancy, always open,
  never decremented), `allowed_upbringings` (blank = any
  Upbringing that can reach the org), `is_active`. Authored on the Organization
  admin page (inline) or standalone via Admin > Societies > Vacancies. It carries
  `NaturalKeyMixin` and `CreditedContent` (so it appears in the Authoring Workbench
  and can be credited) but is **not** in `CONTENT_MODELS` and never reaches the
  corpus export, the same installation-state reasoning as `served_house_choices`.

## Regional flavor: charter questions (facets) + features (#2079; renamed from "aspects" by #4532, ADR-4532-A)

Two deliberately distinct concepts give each realm's (and each noble-type's)
houses a unique creation experience (ADR-0101). Staff authoring a culture-specific
family fact off the CG claim path (a quiddity, a Letter of Marque) follows the same
two shapes; see Recipe 7 in `docs/systems/family-authoring-recipes.md`.

- **Charter question** (was "aspect") — a required, normalized CHOICE; a house's picked answer is its **facet**. `HouseCharterQuestion` (name,
  player-facing prompt, `min_picks`/`max_picks`) attaches to templates via
  `HouseTemplate.charter_questions` (M2M — both Inferna templates can share
  "House Vice" while only the Cinderi template carries a diaspora choice);
  `HouseCharterOption` rows are its catalog. **Catalog-only by
  design** — no free-text answer path (ADR-0101). `HouseClaimFacet` records
  the definer's picks; `_validate_facet_picks` refuses submission unless
  every attached definition is answered within [min, max] with active options
  of that definition.
  - **The catalog is lore-repo content (#2868).** Both models carry
    `NaturalKeyMixin` (definition keys on `name`; option on `definition` +
    `name`) and are registered in `CONTENT_MODELS`, so the rows are authored in
    the content repo and imported — the seeder may no longer invent them
    (`_seed_house_creator` uses `authored_or_sample`, #2698/ADR-0168). Its
    `PLACEHOLDER` catalog only appears under `ARXII_SEED_SAMPLE_CONTENT`.
  - **`HouseCharterOption.codex_entry` (#2868)** binds an option to the
    `CodexEntry` carrying its write-up — Inferna's seven House Quiddities each
    have one. Same shape as `Species.codex_entry` (PROTECT, nullable); exposed
    to CG as `codex_entry_id` on `HouseCharterOptionSerializer` so the option
    card can link its lore. This is a *property of the catalog row*, NOT a
    grant: picking a Quiddity does not award the entry to a character, which is
    what the `*CodexGrant` models do. `HouseCharterQuestion` has no such FK —
    the definition is the question the definer answers, not a lore subject.
  - **An option is a typed thing (#4205, ADR-4205).** Beside `codex_entry` (the
    lore target: a founding battle, a tradition), `HouseCharterOption.being`
    (`WorshippedBeing`, PROTECT) says the option IS a god or a totem. `clean()`
    refuses a being and a lore entry both claimed, and any option on a patron
    question (#5110). `target_entry_id` is the one Codex entry the option opens:
    its own `codex_entry`, else the being's page. Beings are installation rows,
    so the FK leaves the content export (`EXPORT_FIELD_EXCLUSIONS`, the
    `served_house_choices` precedent) and is re-bound in admin elsewhere.
  - **The patron question (#4205, #5110, ADR-5110).** `HouseCharterQuestion.sets_patron`
    marks the one question per charter (`HouseTemplate.clean()` refuses two)
    whose answer is the house's patron, and `patron_tradition` (FK →
    `worship.WorshipTradition`, required on such a question) says which worship
    its gods are of. It has no options: `creator.patron_choices(question)` is the
    active gods of that tradition whose Codex page is public, by name, and the
    reads hand them out in the option shape with `id` the god's
    (`patron_choice_rows`). A pick is a god: `validate_patron_pick` checks it
    against the choices (required when `min_picks` is 1), and it travels as
    `patron_being_id` on the claim (`HouseClaim.patron_being`), as
    `draft_data["family_patron_being_id"]` on the name path, and as
    `patron_being_id` on `almanach_edit_house` (`_apply_patron`, `None` clears).
    `build_family_org(patron=...)` writes `Organization.patron` in the same
    transaction as the facets, on the title path and the name path alike.
    Fixed when the house is defined; afterwards only staff change it. The worship is not set by
    a migration (it is content): staff set it in the question's admin page, and
    a patron question without one offers no gods.
  - **Reads.** Every house surface emits a pick through one reader,
    `almanach_reads.facet_payload` (`definition`, `option`, `description`,
    `being_name`, `target_entry_id`): the org payload's house block, the
    Almanach document, the family read and `family_views`' inherited facts;
    the house block and the document also carry `patron`
    (`almanach_reads.patron_payload`: `being_id`, `being_name`,
    `codex_entry_id`). The org payload passes `public_only` for a reader who is
    not staff, so a patron whose Codex page has stopped being public is not
    named to them. `HouseCharterOptionSerializer` (CG) adds `being_id`,
    `being_name`, `target_entry_id`, and the option cards link the target;
    `HouseCharterQuestionSerializer` carries `sets_patron`. The deity's Codex
    companion (`worship/companion.py`) lists its **Sworn Houses**: published
    organisations whose `patron` is that god, each a site-path link to its
    house page (`CompanionItem.href`).
- **Feature** — a structural cultural FACT, no player input.
  `HouseFeature` (name, unique `slug` as the stable code anchor, player-facing
  description) attaches via `HouseTemplate.features`; at CG it orients the
  definer ("a house of this charter keeps a Black Ledger"), in play it is the
  anchor future systems key off (`org.features` has slug `black-ledger` — data
  row + slug, never a bespoke code path). **Authored content (#2875):**
  carries `NaturalKeyMixin` (`name`) + `CreditedContent` and is registered in
  `CONTENT_MODELS`, the same shape as `HouseCharterQuestion`/
  `HouseCharterOption` below.
- **Shared stylings** — `Organization.words/colors/sigil_description`
  (org-level: gangs and guilds get them free), collected as required claim
  inputs. `primary_color`/`secondary_color` (#6002) are the colors themselves, as `#rrggbb` or
  blank. Staff set them on the house's Almanach page (`almanach_edit_house`), and the Atlas
  shades the land the house owns with the main one ([areas.md](areas.md)). Land writing is a separate, structured surface: see "Definer
  claims" below (`HouseClaimLand`, #3983 Plan B — supersedes the old
  free-text `HouseClaim.lands_writeup` field, dropped in migration 0157).
- **Days of remembrance** (`OrganizationObservance`, #4206) — a house's own
  recurring IC date (`ic_month`, `ic_day`, a `name`, the house's `lore`,
  `display_order`; unique per org on date + name), the same shape as a god's
  `WorshipFeastDay`. A styling, not an aspect: free prose with no catalog
  behind it, which is exactly where ADR-0101 confines free text. Zero or more
  per house. The definer writes them on the House chapter beside the words and
  sigil (`HouseClaimObservance` rows on the claim, `ClaimObservanceDraft` in
  `types.py`, `observances` on the nested submit body; the claim gate
  `validate_observances` requires a name, a month 1..12, a day 1..31 and no
  same-named row on the same date), `materialize_house_claim` copies them onto
  the org, `almanach_edit_house` replaces them wholesale with an `observances`
  list, and staff author them directly in admin (Societies > Organization
  observances) for staff-built houses. Shown on the org page's house block and
  the Almanach house document, each spelled through `format_ic_month_day`
  (`"Masquing 18 (10/18)"`, the `when` key beside the raw month and day). No
  mechanic rides on the day; the calendar and tidings may read it later the way
  they read birthdays and feast days.
- **Materialization** — claim picks become `OrganizationFacet` rows and
  template features stamp `OrganizationFeature` rows (both also directly
  authorable for staff-seeded houses); stylings copy onto the org.
- **Surfaces:** template payloads carry the definitions-with-options tree +
  features (CG panel renders option cards + a features orientation panel and
  gates submit on completeness); the org payload carries stylings + house-block
  `facets`/`features`; `sheet/house` lists words, colors, facets, features;
  admin registers definitions (options inline), features, a read-only
  picks inline on the claim review queue, and a Facets inline on the Organization
  admin (#5064, the staff fallback). **A staff-made house answers its charter
  questions on its Almanach page (#5064):** the house document's `house` section
  carries `charter_questions` (`charter_questions_for_house`: every
  `HouseCharterQuestion` attached to a Family Template of the house's realm, with
  its active options and their `target_entry_id`) beside `facets` (each now with
  `definition_id`/`option_id`); the House chapter renders a select for a
  single-pick question and pressed chips capped at `max_picks` for a several-pick
  one, and the savebar sends the whole list as `facet_option_ids`. A house whose
  realm has no templates shows its answers read-only.
- **Content:** per-region catalogs (deities, vices, virtues, totems, geasa,
  traditions) arrive from later per-region brainstorms — targets: 2 charter questions
  per region (3 only if genuinely fun), ≥1 advantageous RP-usable feature.
  Seeds ship one PLACEHOLDER exemplar of each on the Arx demo template.

## House Stature (#3091, ADR-0209/0210)

Perceived-vs-true deterrence for landed orgs. Models
(`world/societies/houses/models.py`): `StatureBand` (authored percentile
tiers; `threat_multiplier` scales ambient predation; `headline_template` is
the org page's qualitative headline), `HouseStature` (per-org components:
renown/military/economic/allied, `crisis_penalty`, `true_total`,
`perceived_total`, band + previous band, `prestige_rank`, stored
`realm_rank`/`realm_cohort_size`), `StatureShift` (the "why it moved" ledger;
feeds tidings), `PrestigeRankBand` (rank-relative benefits; prosperity bonus),
`OrgPrestigeRank` (rank storage for unlanded orgs).

Services (`stature_services.py`): `compute_components` /
`recompute_stature` (channels: active members, the head's COURT covenant
members, living family kin — sheetless kin weigh `Kinsperson.gifted_rating` —
and union partners: marriage counts both spouses fully to both houses;
consort kinds count half to the senior's house only, gated on a landed Title,
capped per `UnionKind.max_concurrent`; paramour kinds weigh zero),
`converge_perceived`, `apply_death_shock` (vitals death seam),
`apply_pact_shift` (sign/dissolve seams), `crisis_stature_shift`
(open/resolve seams; covert threats hit perceived only after surfacing),
`apply_whisper` (spy campaigns, bounded below true), `assign_bands`
(percentile within org-category cohorts), `assign_realm_ranks`,
`recompute_org_prestige_ranks` (ALL orgs, one contextual ladder),
`apply_prestige_prosperity_drift` (high band + zero open threats → weekly
prosperity bonus; the ~3x income ceiling emerges from prosperity's 0-100
clamp), `weekly_stature_tick` (game_clock processor, before crisis
generation so predation reads fresh bands), `gifted_power_rating` (the first
live `register_gifted_power_rater` — `MOST_POWERFUL_GIFTED` succession now
orders by best class level / gifted_rating), `award_marriage_tier_prestige`
(flat permanent prestige by house tier gap; fires at formation in phase 3).

Surfaces: org API house block `stature` panel (headline/band/trend/components/
ranks; prefetched, zero extra queries), `domain stature` telnet subverb, house
feed + public tidings (`FeedItemKind.STATURE`), spy payouts
(`_stature_lines` on org/military reports; `whisper_stature_delta` route).
Seeds: `world/seeds/stature.py` (bands, rank bands, consort/paramour union
kinds — Luxen's non-recognition is the absence of a row). `TitleTier` is the
six-step noun ladder empire/kingdom/duchy/march/county/barony.


## Org pacts, betrothal & the dossier (#2999, ADR-0212)

`PactKind` (authored levers: `allied_share_pct`, `income_share_pct`,
`non_aggression`, `mutual_defense`) + `OrgPact` (party_a/b, proposed_by,
ratified/dissolved, `BETRAYAL` reason) — the signed-paper sibling of
`MarriagePact` (which stays the embodied instrument). Services
(`pact_services.py`): `propose_org_pact`/`ratify_org_pact` (leadership-gated;
tithe mints an `OrgObligation`), `dissolve_org_pact` (betrayal = permanent
prestige penalty), `flag_betrayal_between` (called from offensive spy-task
resolution), `standing_org_pacts` (stature's allied slot reads these at
their authored share alongside marriage pacts). `Betrothal` + `BetrothalTerm`
(negotiated CommitmentSpec drafts; 25% stature preview both ways;
`break_betrothal` costs standing) and `solemnize_wedding` — the WEDDING
`CeremonyTypeKey` resolves the honorees' active betrothal at
`finish_ceremony` and lands union + marriage pact + tier prestige in one
rite (first in-play caller of `record_union`). **A betrothal is optional
(#4232, ADR-4232):** a consented wedding with no betrothal between the
honorees records the marriage alone through
`world.roster.services.kinship.record_marriage` (no pact, no prestige, no
change of family or name); the betrothal adds exactly what it negotiated.
`solemnize_wedding` reads the wedlock kind through the shared
`wedlock_union_kind()`. **Consent lives at the
ceremony, not the proposal** (#2358 ratified 2026-08-15): the officiant's
`open_ceremony` call mints a `WeddingConsentOffer` per spouse honoree at
ceremony START; `finish_ceremony`'s WEDDING branch refuses to solemnize until
every offer is ACCEPTED (`respond_to_wedding_consent_offer`, account-scoped —
telnet `wedding`, mirrors `CmdSeance`), and a DECLINE aborts the whole
ceremony. `propose_betrothal` itself stays an unconsented house-leader
proposal artifact. The **match dossier**
(`societies/dossier_services.py` + `GET /api/societies/organizations/{id}/dossier/`
+ `/orgs/:id/dossier`) is readable by ANY authenticated player
(a covert organization's answers its members and staff only, 404 for others): band/
perceived/ranks, standing instruments, betrothals, known troubles (covert
crises only via the viewer org's `CrisisIntel`), recent shifts, consort
capacity. Telnet: `CmdPact` (`pact propose/ratify/dissolve/betroth/breakvow/
divorce`). Seeds: cluster `pacts`. Union membership in stature reads the m2m
THROUGH table — never `prefetch_related("members")` (idmapper corrupts
prefetch grouping; see `_union_membership`).

**Divorce & coronation (#2358).** `initiate_divorce(initiator_sheet, union)`
(`pact_services.py`) — either spouse ends a living `Union` unilaterally:
`end_union` (`roster.services.kinship`, the first writer of `Union.ended_at`
since #2062) sets `ended_at`, `dissolve_pact` fires under
`PactDissolutionReason.DIVORCE` (the existing house-level `apply_pact_shift`
alliance reprice — non-punitive, fires for every dissolution reason), then
BOTH spouses take a personal deed-prestige hit via `award_deed_prestige`
(the same channel `award_marriage_tier_prestige` uses) — the initiator's
steeper (`DIVORCE_INITIATOR_PRESTIGE_PENALTY`/
`DIVORCE_OTHER_SPOUSE_PRESTIGE_PENALTY`, PLACEHOLDER magnitudes).
`ANNULMENT` stays the zero-penalty void path. Action `initiate_divorce`;
telnet `pact divorce <union-id>`.
`CeremonyTypeKey.CORONATION` solemnizes an ALREADY-HELD `Title` — no
title-passing mechanics; see `docs/systems/worship.md`'s Ceremony section
for the model/service detail (`Coronation`, `Ceremony.title`).

## Almanach de Catenys (#3983)

The staff feudal-ladder builder + house record: **rungs** (`plant_rung` and friends,
`world/societies/houses/almanach.py`) — real `Area`/`Domain`/`Title` steps of the ladder, with new
`BARONY`/`COUNTY`/`DUCHY`/`EMPIRE` `AreaLevel`s sitting between `CITY` and `CONTINENT` on the
existing Atlas tree (ADR-0309) — two shared **reads** (`almanach_reads.py`), ten **REGISTRY
actions** (`actions/definitions/almanach.py`), and a staff-only **API**
(`almanach_serializers.py`/`almanach_views.py`/`almanach_urls.py`) under `/api/almanach/`. The
React staff console lives at `frontend/src/almanach/` and dispatches every write through the same
actions telnet would.

### Rungs

- **`plant_rung(*, realm, tier, name, parent_title=None, held_by=None) -> Title`** — plants one
  rung's whole seat chain in one call: an `Area` per tier down to the barony at the bottom
  (`_CHAIN_BELOW`), a `Domain` per chain `Area` (`Domain` is 1:1 with `Area`), and a `Title` per
  chain tier, all sharing one seat `Domain` — so a duchy's title always has a concrete barony
  underneath it, never a dangling seat. Unclaimed rungs (`held_by=None`) are left
  `is_claimable=True`. When `held_by` is given, the top title is sworn to its nearest containment
  liege unless it already has fealty of its own, or the liege sits beneath it in the tree (Decision
  3, the "Seawatch inside Ardor" case: a house's own barony sitting inside another house's county is
  HELD, not sworn).
- **`batch_unclaimed(*, parent_title, tier, count, baronies_per_county=0) -> list[Title]`** —
  plants `count` unclaimed rungs under `parent_title`; for a COUNTY/MARCH batch, also plants
  `baronies_per_county` extra unclaimed baronies alongside each county's own seat barony.
- **`name_rung(title, name) -> Title`** — names/renames a rung's `Title`, its own `Area`
  (regenerating the slug), and that `Area`'s `Domain`, together.
- **`liege_for_title(title) -> Organization | None`** — the holder of the nearest HELD ancestor,
  walking `Area.parent` up from `title`'s own rung. Refuses a title that is only an internal member
  of its own chain (a duchy's own unnamed county/barony) — a liege walk must start from a chain's
  TOP title, or it immediately finds its own higher rungs (same owner) and treats the title as its
  own liege.
- **`assign_holder(title, house) -> Title`** — seats `house` on the whole chain, swears it to its
  own nearest liege, and calls `rehome_vassals`.
- **`rehome_vassals(title) -> int`** — re-swears every held chain beneath `title` whose nearest
  held ancestor is now `title`'s holder onto it, and only then: interposition is the only case
  that moves an oath (`_may_rehome_to`). A house `title`'s holder itself answers to — the crown's
  own loose barony lying inside one of its vassals' counties — and a house whose real fealty is
  elsewhere entirely both stay HELD, not sworn; the first would invert the tree and the second's
  primary `FealtyEdge` (and its tithe) is not this rung's to delete. Returns the count moved.
  An oath to a `pledged_liege` is never re-homed by land (#4983).
- **`move_rung(title, new_parent, *, force=False) -> Title`** — reparents a rung's `Area`; a held
  subtree moves only with `force=True`, after which `_swear_again_after_move` re-swears the moved
  chains by containment, pledged oaths excepted (#4983).

The region map's border tools (#4988, `docs/systems/areas.md`: Adjust and the seat drag) are
how a generated or hand-drawn border is corrected afterwards; `move_rung(force=True)` above is
the staff re-parent of a held rung.

### Station, charters and claims (#4983, ADR-4983)

- **`plant_rung(..., station=TitleStation.SEATED)`** — a rung planted titular or potential is
  never `is_claimable`.
- **`set_station(title, station) -> Title`** — sets the whole seat chain (a titular duchy has a
  titular county and barony); a kingdom or empire, or a title that is not seated, loses
  `is_claimable`; nothing else about the rung moves (a titular title keeps its seat chain and its
  holder, if any; tooling never restores a dormant crown, staff do). Refuses a chain-internal
  member and anything `Title.clean` refuses, as a `HousesServiceError`.
- **`set_pledged_liege(title, liege | None) -> Title`** — `liege` must be a kingdom or empire and
  not the title itself.
- **`charter_fief(*, title, fief, basis="") -> CharteredFief`** / **`uncharter_fief(*, title,
  fief)`** — the fief's rank is below the title's; same realm unless `title` is an empire.
- **`chartered_extent(title) -> set[Pip]`** — the union of the chartered fiefs' footprints, the
  map's Historical Charter ghost.
- **`record_claim(title, *, claimant=None, house=None, basis="") -> TitleClaim`** /
  **`withdraw_claim(claim)`** — exactly one of character or house; one claim per person or house
  per title (partial unique constraints).

### Laying out a realm (#4983 slice 2, #4986)

The owner draws each kingdom's outline on the region map; `world/societies/houses/layout.py`
reads a few typed lines and plants and partitions the ladder beneath. One entry per line,
fields split on `|`, a kingdom's duchy lines indented by two spaces:

```
realm | counties 2-6 | baronies 1-4 | capital x1.5
kingdom Umbros | seat Umbros | duchies 5 | capital x2
kingdom Vestyr | duchies 3 | names Vestyr
kingdom East Cinderus | titular | lore The Daeva remnant ...
  duchy Ashfall | counties 3
  duchy Embermarch | sworn Cinderus
kingdom | potential
```

- **`parse_layout(text) -> Layout`** — the grammar: `realm` sets defaults (ranges inclusive,
  drawn deterministically per run; counties default 2-4, baronies 1-2, capital x1.5); a
  `kingdom <name>` line names a drawn KINGDOM rung already on the ladder; `titular` and
  `potential` plant a landless crown instead (an unnamed line must be `potential`); words:
  `duchies`/`counties`/`baronies N|A-B`, `capital xW` (the capital duchy takes W times a
  sibling's counties, rounded half up; every county is even in pips, #5029), `seat <name>` (names the crown's own
  chain county), `names <culture>` (kingdom lines only: that kingdom draws its place names
  from the named culture instead of the realm's, #4994), `held` / `claimable` on a duchy line (`is_claimable` off or on), `sworn
  <crown>` (`pledged_liege`, any realm, KINGDOM or EMPIRE), `chartered <a>, <b>`
  (`CharteredFief` rows, names from this layout or the ladder), `claimed by <character> |
  basis <text>` (a `TitleClaim`), `lore <text>` (the seat `Domain.description`). Every error
  is a `LayoutError` whose text starts `line N:`.
- **`lay_out_land(pips, land, counts, seed_hint, rng_seed)`** (`partition.py`, pure; built
  bottom-up since #5029, ADR-5029) — `tile` splits the kingdom's footprint into `sum(counts)`
  even counties: the capital's seed is the crown's seat pip when it lies inside, else the land
  nearest the centroid; the other seeds go to landmasses in proportion to their size, none to a
  landmass under half a county, so an offshore island joins the county across the water and a
  landmass about a county's size stays whole; tiles grow over 4-connected land and hop water
  when walled in, and are then balanced landmass by landmass, so two counties on one island
  are halves of it; land no tile reached joins the nearest; water inside the outline goes to
  the tile it touches most, so a realm keeps its waters (#4317). `group` then makes the
  duchies, even pips first (the owner's order): each duchy's land target is its share by
  county count, and each pick is the free county whose land is nearest what the duchy still
  needs per county, among its free neighbours when one is within a quarter of that need
  (ties: the most shared border, then the nearest), else the best free county anywhere, so on
  an archipelago a two-county duchy takes an island and a half rather than two halves while
  another holds two islands. A duchy is never smaller than its county count says. Fewer
  tiles come back than asked when the land is short; never an empty one. No `random`: the
  tie-break is a crc32 of the seed and the pip.
- **`preview_layout(realm, layout)` / `lay_out_realm(realm, layout) -> LayoutReport`** — the
  same walk, the second writing one transaction per kingdom (a refused kingdom rolls back
  alone and says why in its `KingdomReport.refusals`). The crown's own seat chain is the
  capital child at every tier (its duchy takes the capital weight, its county the `seat`
  name); every other duchy and county is planted with `plant_rung`, land goes down with
  `set_footprint` (containment moves the kingdom's rows down), every county's seat barony
  takes the county's seed pip and extra baronies the pips farthest from it. Refused whole: a
  kingdom not on the ladder, one with no land drawn, one that already has rungs beneath its
  own chain, a titular or potential name already on the ladder, a `sworn` crown or a
  `claimed by` character that does not exist. The whole layout is refused (`LayoutRefused`)
  when a kingdom line without `names` would draw from a realm whose cultures have no PLACE
  names.
- **Name banks (#4994)** — a realm's *default* bank is the PLACE entries of every culture
  linked to the realm. A *regional* culture (Vestyr, Norbyria and Cinderus in the seed) carries
  no realm link, so it never leaks into a default bank; a kingdom line reaches it with
  `names <culture>` (case-insensitive). An unknown culture, or one with no PLACE entries,
  refuses that kingdom only; a layout whose every kingdom names a culture needs no realm bank.
  `world/seeds/place_names.py` holds the eight banks (name and weight; agent-drafted, owner
  reshaped) and `ensure_place_names()` loads them, idempotent and never moving an edited
  weight; it runs with the `npc_services` seed cluster, beside `ensure_name_cultures()`. On a
  populated database (production) the banks are pasted instead: Admin > Import Data > Place
  names from a table (`culture | name | weight`, additions only, #5001).
- **Names** — `NameCulture.realm` links a culture to its realm (#4986, the seed links the five);
  `NameCultureEntry` rows of the `NamePart.PLACE` part are the bank. Every duchy and county
  takes one, heaviest weight first with a stable per-run shuffle among equal weights, without
  replacement (`Title.name` is unique across every realm when set, so names any ladder bears
  and names the layout itself gives are skipped); when the bank runs dry the rung is planted
  unnamed (the ladder's Undefined), never with a repeat. A name the layout gives that any
  title already bears, or that it gives twice, is refused at preview with its line. The seat
  barony stays unnamed: `Title.name` and `Domain.name` are both unique when set, and its
  county took the `seat` name. A duchy the walk plants is a CG
  slot only when its line says `claimable` (`held` is the default); counties and baronies keep
  `plant_rung`'s default.
- **Figures** — county population `120 * pips` (slice 2 of #5069 replaces the constant
  with terrain capacity); a duchy and above have no Domain (ADR-5069-A), so their numbers
  are sums on read and only their figure prose is written, onto the rung's `Area.description`;
  prosperity 65 on the capital child, 45 on the others; every generated `Domain.description`
  starts with `PLACEHOLDER:` so the lore pass finds them; a `lore` word replaces it.
- **Action** `almanach_lay_out` (`realm_id`, `layout`, `commit`; staff only): `commit=false`
  previews; `data` carries `LayoutReport.as_data()`. The realm ladder page's **load preset…**
  button opens `LayOutDialog` (`frontend/src/almanach/ladder/LayOutDialog.tsx`, titled "Load
  preset for <realm>", the owner's word for the pasted text, #5054): a textarea, Preview
  renders the report per kingdom, Load plants and refetches the ladder and the region maps;
  the last text is kept per realm in `localStorage`. The dialog is capped at the viewport and
  the text and report scroll inside it, so the buttons never leave the screen (#5054).

### House record

- **`set_house_state(house, state)`** — the house's `HouseState` lifecycle standing.
- **`publish_house(house)` / `unpublish_house(house)`** — the Almanach's own visibility flag
  (`Organization.published_at`, null = draft); publishing also makes sure the house has its ORG player channel (`provision_org_channel`, #3299; access is derived live, so there is no audience to sync).
- **`describe_demesne(*, domain, description, hall_name, land_shape_names)`** — writes a demesne's
  public description, its hall (a BUILDING-level `Area` under the domain's own `Area` — refused if
  its name repeats the demesne's own name; a domain and its seat hall are two distinct nouns, the
  land and the building on it, ADR-0310), and its `LandShape` tags.
- **`plan_estate(*, house, city_area, name, description, district=None)`** — plants an estate
  `Area` under a city (or a named district within it) and records the house's active
  `LocationOwnership`.
- **`add_household_member(*, house, kinsperson, rank=None, position="")`** — records a
  household member as a filled retainer `Vacancy` at the house's `Household` rank (minted
  lazily,
  one tier below the org's current lowest rank, the first time a household member needs it). Never
  a `kin_node`/`kin_pool` Vacancy — that link is what marks an appable kin slot a definer can claim
  at CG, and a household member is staff/service-placed, never appable (ADR-0311). A sheeted
  kinsperson with a primary persona additionally gets a real `OrganizationMembership` at the
  Household rank. `position` titles a named place (a Steward); left blank it falls back to the
  member's own ward key, `Ward: <name>` — `Vacancy` is unique on `(organization, name)`, so a
  shared "Ward" title made a second ward take the first's row. That name is the row's KEY, not its
  label: `household_position_label(vacancy_name)` is what the household read calls it (a ward row
  is plainly "Ward"; anything else is called exactly what it is titled), so the document reads
  "Marisol · Ward", never "Marisol · Ward: Marisol".
- **`open_household_position(*, house, position) -> Vacancy`** — posts an OPEN household position:
  a titled post with nobody in it yet ("Master-at-arms · position · open"), a retainer `Vacancy` at
  the same `Household` rank with `count_remaining=1` and no holder. No `Kinsperson` is minted — a
  post is not a person, and `record_kin` refuses a `position` relation outright for that reason.
  `Vacancy` is unique on `(organization, name)`, so re-posting the same title re-opens the same row
  and an existing holder on it is left alone (filling a post is `add_household_member`'s job).
- **`record_public_belief(kinsperson, *, believed_deceased)`** — sets what the public record
  believes about a kinsperson's death, independent of `Kinsperson.is_deceased` (the private truth,
  ADR-0312); see `docs/systems/kinship.md`.

### Reads

- **`ladder_for_realm(realm, *, for_definer=False, held=None) -> LadderPayload`**: one `LadderRow` per
  `Title` in the realm (state, seat, demesne, vassals, sworn-to, per-tier unclaimed counts).
  Since #6163 a row also carries `family_id` (the family of the house that holds it, null for
  none), `land_line` (the description of the land's own `Area`) and `land_text` (the
  description of the `Domain` on that area; a duchy and above have no domain, so no long
  text). Both texts are "" when empty or a "PLACEHOLDER" text. Character creation's Pick a
  Family screen reads all three.
  `chain_top_id` is the title_id of the chain top a row belongs to (itself, for a top; a title
  with no `seat_domain` is always its own top, #4237): that is what a client keys chain
  membership on, because `comes_with` carries the top's NAME and is
  therefore `""` for an undefined top — exactly the rows a definer claiming an undefined slot most
  needs grouped. `claimant_name` is the first `TitleClaim` on the rung, the character's key or
  the house's name (`""` when nothing contests it); `station` rides on every row (#4983).
  `for_definer=True` hides any rung whose own house, or any held house above it, isn't published
  yet — an unclaimed rung stays visible as long as nothing unpublished sits above it.
  `held` (a `HeldPicks`, #6162) is read on the definer cut only: a row whose title is in
  `held.title_ids` is left out, and so is not counted in `unclaimed_by_tier`. The staff cut
  always lists every land. The ladder view passes the viewer's hold set
  (`holds.held_against(user)`) on the definer cut.
- **`document_for_house(house, *, viewer, staff) -> HouseDocument`** — the whole Almanach house
  page in one read: `house` (the charter block), `family` (viewer-gated kinship tree, same
  visibility contract as every other kinship read), `household` (retainer Vacancies at the
  Household rank), `realm` (the house's own sworn-to/demesne/vassals standing, plus `realm_id`,
  `default_tithe_pct` and `realm_theme` off `realm_for_house` — the theme is what gates Gentry as a
  standing a Luxen house may take), `lands` (held baronies + what they produce), `estate` (owned
  buildings sitting under a city). `staff=True` reads the family with the omniscient viewer, so a
  believed death shows as a living person the world thinks is dead; every other viewer reads the
  belief as the truth (see `docs/systems/kinship.md`). `family` also carries the two stored facts
  the tree is labelled by (#5114): `head_id`, whoever holds the house's top title today (null when
  it holds none or the title is vacant), and each node's `basis`, their active membership's basis
  in this family ("" for a relative who is not of the name). The page seats a couple by `basis`
  (the one born to the name on top, the one who married in beside them as consort) and prints
  "head of house" on `head_id`. It never reads either from the order people were entered in.

Both reads share one in-memory pass over the realm's `Title`/`Area` graph (`_realm_graph`,
`_build_rows`) rather than per-row queries — the area-closure materialized view is Postgres-only
and unavailable on the SQLite test tier. The graph also loads the realm's claims once
(`first_claim_by_title`).

- **`rung_document(title) -> RungDocument`** (`almanach_pages.py`) gains `chartered_fiefs`,
  `chartered_by`, `claims` and `chain` (the realm first, then every rung above by containment,
  nearest last; inner chain rungs included since #5116, so a county under the empire's own
  duchy names the empire, its kingdom and its duchy) and the title block carries `station` and `pledged_liege` (#4983). Its `demesne` is
  the rung's own Domain, so it is `None` above county (#5069) and, where present, its
  `population` is `demography.population_now` (the people by formula, never the stored base)
  beside a `population_capacity`. Its `events` are the open regional events over the rung's
  land, over it or beneath it (kind, area, severity; never the GM note), and the title block
  carries `area_id` so staff can open one here (#5080). On the title page
  these are **Events** (each open event with Close; a picker of the authored kinds, a severity
  and Open, which strikes this rung's own area; #5080), **Holdings** (the rungs beneath, in two groups, **Held** by this house and held by
  **Vassals**, each row with its people; "nothing" when a titular title holds no land; #5069
  slice 2 replaced "Present Holdings"), **Historical Charter** (the chartered fiefs, whose charters hold this rung, and every
  "claimed by X" line), the chain rail above, and a globe beside the heading ("View on the
  map" to a screen reader) that opens the Atlas on the first region map with this title
  selected (`world-builder/atlas/mapFocus.ts`). The name field stands alone under the heading,
  "Name" as its placeholder, and saves on Enter or when focus leaves (#5017). Under "held by"
  the **ruler slot** (`title/RulerSlot.tsx`) names who holds the title in person: empty it
  reads "Undefined ruler"; opened, it lists exactly who the rule below accepts, read off the
  house document's tree (members of the family, and anyone in an open wedlock union with one
  per the tree's `unions` edges, which carry `confers_wedlock` since #5017; the dead last,
  "married in"/"rip"/"PC" after a name), narrowed by typing, with "Add family member" at the
  foot (`almanach_create_kin` then `almanach_set_holder`); set, the ruler's name links to
  their page and a pencil reopens the list. It is never a search of everyone by name, and a
  dalliance partner or an ex-spouse, whom the tree draws, is not offered.
  The page builds for an inner chain rung too (the empire's own kingdom, a kingdom's own
  duchy, planted with the top and sharing its seat): the liege walk (`liege_for_title`,
  which refuses a non-top through `_require_chain_top`) runs only when `graph.is_top(title)`,
  and an inner rung's `sworn_to` is its chain top's name from `_row_for` (#5011). A ladder
  row also carries `sworn_to_house_id` or `sworn_to_title_id`, whichever the name is, and
  the staff ladder links Held by to the house's page and Sworn to to that house or title
  (`LadderTable`'s `linked`; the CG ladder stays text) (#5106). When the
  document request fails, the page shows the error and a "Try again" button instead of
  "Loading the domain…" (#5011).
- **The trail over every Almanach page** (`frontend/src/almanach/shared/Crumbs.tsx`, #5039) is
  the way back up: Almanach, then the realm's ladder, every chain top above the rung (the
  document's `chain`), and the page itself. A person's trail passes through their family (the
  house page when the family has an organization), a family's through its realm. Every step
  but the last is a link; the last is the page.

### Ladder rules

- **State**: `Titular` or `Potential` when the rung's `station` says so, else `Held` when a rung
  has a house, else `Unclaimed`. `is_defined` (has a name) and holding are independent axes — an
  undefined rung can still be `Held`. The house creator's picker
  (`claimable_titles(realm=None, *, held=None)`) offers only seated titles below kingdom, never a
  chain-internal rung; no kingdom or empire is ever claimable in character creation (#4983).
  `held` leaves out a land another live application holds (#6162); with `None` it leaves out nothing
  more. A rung's `Held` state is a house standing there, which is a different thing from a held pick.
- **Seat / demesne**: every rung's title carries a seat chain down to the barony at its bottom
  (`plant_rung`); "demesne" counts BARONY-tier titles a house holds anywhere in its own Area
  subtree — a barony seated inside a vassal's own county is still the house's own land (Decision
  3), not only the baronies on its own top chain. Only the chain's county and barony carry a
  `Domain` (#5069); the liege walk, the map's holder read and a tax levy's controller all go
  through `house_holding_area`, which reads the `Title` standing on a rung above county.
- **Vassals**: direct child rungs that don't sit on the row's own chain; an unclaimed row counts
  child rows, a held row counts the distinct houses among held children (one house holding two
  direct child chains counts once).
- **Liege by containment**: a chain-top row's "sworn to" walks `parent_title_id` up to the nearest
  HELD ancestor and reports that house's name; when the row itself is held, a `(crown)` suffix
  marks a liege that holds the realm's highest present tier. A held `pledged_liege` comes first,
  on the ladder and on the title page, the rule `assign_holder` writes (#4983).
- **Re-homing**: `assign_holder`/`rehome_vassals` re-swear any held chain beneath a newly-seated
  title whose nearest held ancestor is now that title's holder — containment, not standing fealty,
  decides who is whose vassal until someone swears otherwise.

### House state / published lifecycle

`Organization.house_state` (`HouseState`: `standing`/`in_exile`/`extinct`/`gentry`) is the house's
lifecycle standing, set by `set_house_state` — recorded once on the house itself, never inferred
from individual members' `OrganizationMembership.exiled_at` rows (ADR-0313). A second house's
claim on a title another house holds is a `TitleClaim` row with `house` set (#4983 moved it off
`Title.claimant_org`); no service presses a claim into a holder change yet. `Organization.published_at`
(null = draft) is the Almanach's own visibility flag, set/cleared by `publish_house`/
`unpublish_house` — see "Ladder rules" above for how a `for_definer` read hides unpublished rungs.

**Dormancy (#5069 slice 3, ADR-5069-A).** `Organization.dormant_since` (null = awake) marks a
house nobody plays. `houses.dormancy.mark_dormant_houses` runs first in `run_weekly_economy`:
one set-based statement stamps every awake organization that has a `family`, has an income
stream, and has no live member whose character sits on the roster under an account that logged
in within `DominionConfig.dormancy_window_days`. Presence is the test, never actions: a house in
a lull keeps accruing, uncapped; a staff-made house whose roster characters nobody has taken up
(House Katta) sleeps. While dormant, the income, materials, interest and obligation phases skip
the organization's side, so an apper finds the pool as the last player left it; the land under
it keeps running by formula (dormancy freezes accumulators, never equilibria). Waking is
event-driven: `wake_houses_for(account)` from `Account.at_post_login` and from
`approve_application`, one statement each. An organization with no family (a guild, a temple) is
never dormant: nobody can app into it and hoard. `dormant_since` is admin and staff API only.
Every phase of the weekly run logs rows touched and wall time (the tick budget).

### Definer claims: kin placement + claim grants (Plan B, #3983)

A definer's claim writes more than a title now — a whole kin tree and land
writeup, nested under the `HouseClaim` row (`world/societies/houses/types.py`
carries the plain, model-free draft shapes a serializer builds):

- **`ClaimKinDraft`** (`name`, `relation` — a `ClaimKinRelation`:
  `head`/`mother`/`father`/`spouse`/`sibling`/`child`/`grandparent`/`ward`/
  `position` — `gender_id`, `age`, `is_deceased`, `born_into_id`, `basis`,
  `is_household`) and **`ClaimLandDraft`** (`title_id`, `land_name`,
  `description`, `hall_name`, `land_shape_names`) are what `submit_house_claim`
  takes and stores as `HouseClaimKin`/`HouseClaimLand` rows (`sort_order` on
  the kin rows preserves authoring order; `HouseClaimLand` is one row per
  claimed title, unique on `(claim, title)`).
- **`claim_grants(title, *, withheld=frozenset()) -> list[Title]`**: everything a claim on `title`
  seats the house on: the title's own seat chain (`_require_chain_top`,
  sorted top-first by `TITLE_TIER_RANK` — the chain's own DB order is
  alphabetical by tier name, not rank) plus every houseless barony lying
  directly inside one of the chain's areas that isn't itself a member of
  another chain (a county's own seat barony always stays with its county,
  never double-listed). A duchy claim's grants read duchy, county, barony,
  then any loose baronies the chain swallows. `withheld` is a set of title pks the extras leave
  out: the baronies another live application picked directly, which stay with it (#6162). The
  chain itself is never withheld. Callers pass `held.direct_title_ids`: `_validate_kin_and_lands`
  (written lands), `_seat_claim_lands` (building the house at approval) and
  `claimed_rows._keep_house_lands`.
- **`submit_house_claim`'s kin/land gates** (`_validate_kin_and_lands`): at
  most one HEAD row; every land row's `title_id` must be in the claim's own
  `claim_grants`; an undefined title's (`title.name == ""`) land row needs a
  `land_name`; a hall name may never repeat the land's own name
  (case-insensitive — `describe_demesne` refuses it again at materialize
  time as a backstop); `estate_name` requires the draft's starting realm to
  already have an `Area.is_capital` row ("That realm has no capital yet.");
  a GRANDPARENT row needs a MOTHER or FATHER row; `founder_relation`
  CHILD/SIBLING/SPOUSE needs a HEAD row, and POSITION is refused outright (a
  post is not a person); a WARD or POSITION row needs a name, since it titles
  its own `Vacancy`; and a `land_name` already borne by any `Title` or
  `Domain` — or used twice in one claim — is refused (`land_name_is_taken`).
  Both names carry a partial unique, and `name_rung` writes them at finalize,
  so without this gate the collision surfaced as an `IntegrityError` at the
  last step of character creation.
- **`record_kin(*, house, name, relation, ..., node=None) -> tuple[Kinsperson, Vacancy | None]`**
  (`almanach.py`) — the shared kin-writing engine both `AlmanachEditKinAction`
  (below) and definer finalize place a node through. Creates a fresh
  `Kinsperson` unless `node` is given (letting the definer's own already-
  existing node be placed by whatever `founder_relation` names); a blank
  `name` on a freshly created node marks a future app-in slot
  (`is_appable=True`, no sheet — the exact shape `open_slots_for` surfaces).
  Edges (`parent`/`parents`/`child`/`spouse`) wire unconditionally whenever
  given; membership is relation-driven (HEAD gets FOUNDING/BORN, SPOUSE gets
  MARRIED_IN, CHILD with no explicit `basis` runs `recognize_birth` and joins
  as BORN when no rule enrolls them (#5114: never LEGITIMIZED, which wears the
  taken-in particle), any relation WITH a `basis` joins on it directly; a
  `born_into` naming the house's own family adds no second membership) — WARD rows never get a
  family membership (household retainers are staff-placed, not family), and a
  POSITION relation is refused outright: an open post is a bare `Vacancy`
  (`open_household_position`), never a person.
- **`materialize_house_claim` seats the whole grant**: `claim_grants(top)`
  once, `assign_holder` on the chain top (which seats every chain member at
  once) and on each loose-barony extra individually (`assign_holder` refuses
  a title that isn't its own chain's top); land rows then `name_rung` an
  undefined title and `describe_demesne` whichever rungs the definer wrote
  land for. Kin place in order — head, then parents, then grandparents, then
  spouse, then siblings, then children, then wards — each via `record_kin`,
  while each POSITION row becomes an open post
  (`open_household_position`); the definer's own node places last, by
  `HouseClaim.founder_relation` (HEAD places the definer directly; anything
  else places the already-written HEAD row first and the definer relative to
  it, always on `MembershipBasis.BORN` for a CHILD/SIBLING/parent placement —
  a legitimized basis would style the definer's own name with the taken-in
  particle). `HouseClaim.founder_is_heir` stays a claim fact only — `Title` has no
  heir field of its own, so nothing writes it anywhere yet. An optional estate
  (`plan_estate`) plants under the draft's (or the sheet's) starting realm's
  capital `Area`.

### Definer mode (#3983 Plan B Task 7)

The CG-facing surface built on top of "Definer claims" above: a definer picks a land on the
Pick a Family screen (#6163; see [character_creation.md](character_creation.md), "Pick a
Family"), writes the house's charter/kin/lands/estate in the browser, and submits
once. No `HouseClaim` exists before that submit; see ADR-0314 (the browser-draft rule): the
house itself (charter, kin, lands, estate) lives in `localStorage`
(`frontend/src/almanach/definer/definerDraft.ts`), and a definer who abandons the Lineage stage
leaves no `HouseClaim` row behind, only the `CharacterDraft`. The one thing that reaches the server
earlier is the picked land, which ADR-6162 amends the rule for: it is written to
`CharacterDraft.claimed_title` at the pick, so the application holds it.

**Held lands (#6162, ADR-6162).** A land another live application holds is not offered
(`claimable_titles(held=...)`, and the definer cut of the ladder leaves its row out), and a held county
holds its seat chain and the loose baronies `claim_grants` would give it, except a barony another
live application picked itself. `submit_house_claim` writes `draft.claimed_title = title` in the
same transaction as the `HouseClaim`, and `_validate_claim` refuses a second filing when the title
is in `held_by_others(draft).title_ids`, with "Another application is defining that house."
(`HOUSE_BEING_DEFINED_MESSAGE`). A denied, withdrawn or idle application's claim therefore no
longer blocks its land. `HouseClaim.title` has no uniqueness constraint, so a second claim on the
same title is possible once the first application's hold has ended. The rule for when a hold is
live is in [character_creation.md](character_creation.md), "Picks are held for their application".

- **Reads, and their permissions** — every definer read sits under `/api/almanach/` or
  `/api/character-creation/`, gated per endpoint (not a blanket staff-only surface — see the API
  section below for the full split): `AlmanachRealmViewSet` (`/api/almanach/realms/`,
  `/ladder/?for=founder`, `/charter/`) is open to any authenticated account, same for
  `LandShapeViewSet` (`/api/almanach/land-shapes/`); `AlmanachHouseViewSet`
  (`/api/almanach/houses/`, `/document/`) stays `IsAdminUser`. Character-creation's own
  `ClaimableTitleViewSet` (`GET /api/character-creation/house-titles/`) lists every
  `is_claimable=True, house__isnull=True, holder__isnull=True` title with its `templates_for_title`
  options, minus the two the ladder also hides: a title whose containment liege is unpublished, and
  a title that is only an internal member of its own chain (`_validate_seat_gates` would refuse
  either on submit, so neither is a real target here), and minus a land another live
  application holds (the viewer's hold set is passed to `claimable_titles`, #6162).
- **The charter** (`charter_for_realm(realm) -> RealmCharter`, `almanach_reads.py`) — the definer's
  defaults BEFORE any claim exists, read straight off the realm's tier-less fallback
  `HouseTemplate` (or its first by name): `succession_law` (`{name, codex_entry_id}`),
  `particle` (the realm's blank-floor Noble particle, `{born, taken_in}`), `quiddity_prompt` (the
  template's first charter question's prompt), and `capital_name` (`Area.objects.filter(realm=
  realm, is_capital=True).first()`, `""` when the realm has none yet — the definer Estate leaf
  reads this to show where an estate will sit before the definer writes anything).
- **The nested submit payload** — `POST /api/character-creation/drafts/{id}/house-claim/`
  (`HouseClaimSubmitSerializer`), one call carrying the whole claim:

  ```json
  {
    "title": 42,
    "template": 7,
    "house_name": "House Ashgrave",
    "backstory": "...",
    "words": "...",
    "colors": "...",
    "sigil_description": "...",
    "facets": [{"definition": 3, "options": [11]}],
    "mercy": 2, "method": 0, "status": -1, "change": 0, "allegiance": 1, "power": 0,
    "founder_relation": "head",
    "founder_is_heir": false,
    "kin": [
      {"name": "Lady Osrin", "relation": "spouse", "gender": 2, "age": 34,
       "is_deceased": false, "born_into": null, "basis": "", "is_household": false}
    ],
    "lands": [
      {"title": 42, "land_name": "Ashgrave", "description": "...",
       "hall_name": "Ashgrave Keep", "land_shapes": ["Hills", "Forest"]}
    ],
    "estate": {"name": "Ashgrave House", "description": "..."}
  }
  ```

  `HouseClaimSubmitSerializer.validate()` converts `kin`/`lands` straight to
  `ClaimKinDraft`/`ClaimLandDraft` (no service call — the automated gates run inside
  `submit_house_claim` itself, dispatched by the view); `GET` on the same URL returns the draft's
  existing claim (404 when none) via `HouseClaimStatusSerializer`, the same shape the draft's
  Lineage stage re-reads on reload.
- **The rows `materialize_house_claim` writes**, at CG finalization (approved claims only):

  | Row | What |
  |-----|------|
  | `Family` + `Organization` (+ rank ladder + fealty) | via `build_family_org`, same seam the name-path family builder uses |
  | `Organization.words`/`colors`/`sigil_description`/`*_override` | the six stylings/principles |
  | `CharacterSheet.family` | the definer's own sheet joins the new family |
  | `Title.house`/`is_claimable` on the whole `claim_grants(title)` list | `assign_holder` on the chain top, again per loose-barony extra |
  | `Area.name`/`Domain.name` on an undefined land row | `name_rung` |
  | `Domain.description`/`hall`/`land_shapes` | `describe_demesne`, only where the definer wrote something |
  | `HoldingKind` rows on the seat `Domain` | `add_holding` per `template.holdings` |
  | `Kinsperson`/`FamilyMembership`/parentage/union edges | `record_kin`, head first, then parents, grandparents, spouse, siblings, children, household — then the definer's own node, by `founder_relation` |
  | `Title.holder` | the placed head-of-house node |
  | `Area` (+ `LocationOwnership`) for an optional estate | `plan_estate`, under the draft's (or sheet's) realm capital |
  | House ORG channel | `provision_org_channel` (#3299) |
- **Admin review** (`HouseClaimAdmin`, `world/societies/admin.py`) — `HouseClaimFacetInline`/
  `HouseClaimKinInline`/`HouseClaimLandInline` render the definer's whole write-up read-only on the
  review queue (`can_delete=False`, no add permission); `approve_claims`/`reject_claims` actions run
  `approve_house_claim`/`reject_house_claim`. Approval is the human greenlight only — materialization
  still waits for CG finalization, so approving a claim never creates rows by itself.
- **`lands_writeup` carried forward** (migrations 0155-0157) — the pre-Plan-B `HouseClaim
  .lands_writeup` free-text field is gone; its data moved to a `HouseClaimLand` row on the claim's
  own title (`description=lands_writeup`, a `RunPython` data migration, ADR-0237 restructure) before
  the column itself was dropped in a separate schema-only migration, per the schema/data split.

### Actions (`actions/definitions/almanach.py`)

Twenty-four REGISTRY actions, `category="almanach"`, `target_type=SELF`, all gated
`StaffOnlyPrerequisite`: `AlmanachPlantRungAction` (`almanach_plant_rung`, with `station`),
`AlmanachBatchUnclaimedAction` (`almanach_batch_unclaimed`), `AlmanachNameRungAction`
(`almanach_name_rung`), `AlmanachAssignHolderAction` (`almanach_assign_holder`, kwargs `title_id`,
`org_id`: `almanach.assign_holder`, seating an existing house on a rung's whole chain, vacant or
held, #4614), `AlmanachVacateHolderAction` (`almanach_vacate_holder`, kwarg `title_id`:
`almanach.vacate_holder`, the inverse, #4615), `AlmanachSiteHoldingAction` (`almanach_site_holding`: `holding_id` plus
`room_id`/`field_id`/`building_id`, over `resolve_holding_site` and `site_holding`),
`AlmanachRenameHoldingAction` (`almanach_rename_holding`) and `AlmanachRemoveHoldingAction`
(`almanach_remove_holding`: `almanach.remove_holding` drops the holding and its income stream,
refused while the stream has uncollected income or is still referenced) (#4616),
`AlmanachSetCapacityAction` (`almanach_set_capacity`: `domain_id` plus `capacity`, a number or
null; `demography.set_capacity_override` rebases the people, writes `Domain.capacity_override`
and recounts, so a staff figure stands in for the terrain's until cleared; the barony page's
capacity control, #5069 slice 2), `AlmanachOpenRegionalEventAction` (`almanach_open_regional_event`:
`kind_id`, `area_id`, optional `severity_pct` 1-100 and `note`; `regional_events.open_regional_event`,
#5080) and `AlmanachCloseRegionalEventAction` (`almanach_close_regional_event`: `event_id`;
refused when the event is already closed),
`AlmanachDeleteRungAction` (`almanach_delete_rung`: `almanach.delete_rung` removes a
chain's Titles, Domains and Areas, refused while held, with rungs, holdings or rooms beneath, or
when something else still points at the land) and `AlmanachMoveRungAction` (`almanach_move_rung`,
`title_id` + `parent_title_id`: `almanach.move_rung` reparents the rung's Area, refused for another
realm, a parent that is the rung or beneath it, a wrong tier, or a held subtree; `force` moves a
held subtree and re-swears it, #4983) (#4617), `AlmanachSetStationAction` (`almanach_set_station`,
`title_id` + `station`), `AlmanachSetPledgedLiegeAction` (`almanach_set_pledged_liege`, `title_id`
+ `liege_title_id`, empty to release), `AlmanachCharterFiefAction` (`almanach_charter_fief`,
`title_id` + `fief_title_id` + `basis`), `AlmanachUncharterFiefAction` (`almanach_uncharter_fief`),
`AlmanachRecordClaimAction` (`almanach_record_claim`, `title_id` + `sheet_id` or `house_id` +
`basis`), `AlmanachWithdrawClaimAction` (`almanach_withdraw_claim`, `claim_id`) (#4983),
`AlmanachLayOutAction` (`almanach_lay_out`, `realm_id` + `layout` + `commit`; see "Laying out a
realm" above) (#4986),
`AlmanachEditHouseAction` (`almanach_edit_house` — charter fields, house
state, succession law default, and a wholesale `OrganizationFacet`/`OrganizationFeature`/
`OrganizationObservance` replace; an `observances` row is `{ic_month, ic_day, name, lore}`,
#4206; `patron_being_id` sets the house's patron to a god its realm's patron question
offers, `None` clears it, #5110), `AlmanachSwearAction` (`almanach_swear`), `AlmanachDescribeDemesneAction`
(`almanach_describe_demesne`), `AlmanachAddHoldingAction` (`almanach_add_holding`),
`AlmanachPlanEstateAction` (`almanach_plan_estate`), `AlmanachEditKinAction`
(`almanach_edit_kin`), `AlmanachPublishAction` (`almanach_publish`).

In the staff UI, `almanach_name_rung` is called from the rung's domain page
(`/staff/almanach/titles/<id>`, `TitlePage`): an unnamed rung gets a Name field, a named one
Rename (#4612). The realm ladder links every rung's name, and the `Undefined` chip of an unnamed
one, to that page (`LadderTable`'s `rowHref`); selecting a row for the plant/batch savebar is the
tier label's job there. The Definer Almanach passes no `rowHref`, so its names stay selection
buttons.

The same page seats an existing house: a "house" select and Seat button, offered only on a
chain's top title (`assign_holder` refuses an inner chain member), over `almanach_assign_holder`
(#4614). Create Family stays the way to seat a brand-new family. A held chain-top rung also offers
Vacate (a second press confirms): the chain returns to unheld and claimable, its Domains lose
their owner, and a house sworn to the old holder by the land it holds beneath is re-sworn to the
nearest remaining liege, or released when none is left (#4615). Each holding row on the page (`title/
HoldingRow.tsx`) renames, removes (second press) and, for land holdings, places itself on a room
found by name. A farm's field and a building holding's building have no finder yet, so those two
site kinds are placed through the action only (#4616). A chain-top rung's page also offers Move
under (a select of the realm's rungs) and, while unheld, Delete rung (second press; lands on the
realm ladder after) (#4617).

`AlmanachEditKinAction` mints a new family-tree/household node on create (`kinsperson_id`
absent, via `almanach.record_kin` — see "Definer claims" above, the same engine definer finalize
uses), or edits an existing one (`kinsperson_id` given). An update touches ONLY a plain field
(name/gender_id/age/is_deceased/believed_deceased) whose kwarg was actually passed — an absent
kwarg leaves the value untouched, and a `gender_id` passed as falsy still clears the gender, since
it's the kwarg's ABSENCE, not its value, that makes a field a no-op. An update refuses outright
when `kinsperson_id`'s `family_id` isn't the house's own family, or when any relation-only kwarg
(`relation`/`parent_kinsperson_id`/`spouse_kinsperson_id`/`relative_kinsperson_id`/
`born_into_family_id`) rides along with `kinsperson_id` — relation, marriage, membership and
household side effects run exactly once, at creation, and never re-fire on a later edit.

On create, **every relation is anchored to somebody**: `child` takes
`parent_kinsperson_id`, `spouse` takes `spouse_kinsperson_id`, and
`mother`/`father`/`sibling`/`grandparent` take `relative_kinsperson_id` — the person the new node
is written relative to (a parent of that relative; for `sibling`, a node sharing that relative's
own parents; for `grandparent`, a parent of a relative who must itself be somebody's parent). All
four join the family on `MembershipBasis.BORN`. Unanchored, those four wrote no edge and no
membership at all, so `family_tree_for` never listed the node and nothing could select it again.
`relation="position"` is not a person: it posts an open household `Vacancy` titled by `name`
(`open_household_position`) and returns only its `vacancy_id`; a `ward` needs a name of its own,
since it titles its own row.

### API (`almanach_views.py`, `almanach_urls.py`)

DRF viewsets under `/api/almanach/`, permissioned per endpoint rather than a blanket staff-only
surface — Plan B Task 3 opened the reads a definer mid-draft needs (fixed here per "Docs Are
Directives": this section previously read staff-only across the board):

- `AlmanachRealmViewSet` — `IsAuthenticated` (any logged-in account): `GET /api/almanach/realms/`,
  `GET /api/almanach/realms/{id}/charter/` (`charter_for_realm`, above). Its `/ladder/` action adds
  one further check of its own: `GET .../ladder/?for=founder` stays open to any authenticated
  account (hides rungs under an unpublished house, see "Ladder rules" above), but
  `?for=staff` (the default) 403s for a non-staff account.
- `AlmanachHouseViewSet` — `IsAuthenticated, IsAdminUser` (staff-only): `GET
  /api/almanach/houses/` (`?realm=<id>` filters through the family's own `origin_realm` — an
  `Organization` has no realm column of its own) and `GET /api/almanach/houses/{id}/document/`.
- `LandShapeViewSet` — `IsAuthenticated`: `GET /api/almanach/land-shapes/`.
- `AlmanachRegionalEventViewSet` — staff-only: `GET /api/almanach/regional-events/`
  (`?realm=<id>` through the struck area's realm, `?active=true` for the open ones, `?kind=`,
  `?area=`; kind, area, realm, severity, dates and the GM note); the Atlas shades the open
  events' land. `AlmanachRegionalEventKindViewSet` — staff-only: `GET
  /api/almanach/regional-event-kinds/`, the title page's picker (#5080). Both are reads;
  opening and closing go through the two actions above, or the admin (its add form and
  Close action call the same service).

Definer-facing house-claim endpoints live under `/api/character-creation/` instead (see "Definer
mode" above): `GET`/`POST /api/character-creation/drafts/{id}/house-claim/` and `GET
/api/character-creation/house-titles/` (`ClaimableTitleViewSet`).

### Every family, every person (#4239, ADR-4239)

The Almanach is the one place every family lives, noble, crime or commoner, and a browser of
the world's graph: a page per person, per house or family, per realm (the ladder) and per
domain (a rung), every link on a page a slot, and a slot whose other end does not exist yet
creates it in place. The admin stays as an escape hatch and nothing is removed from it.

**Services** (`almanach.py` unless noted; keyword-only, atomic, `HousesServiceError` with a
`user_message` on refusal):

- `create_family(*, kind, name, realm, created_by, template, holding, title_tier, title_name,
  parent_title, holder, home_domain) -> CreatedFamily`. A family type that does not style as
  a house, with `HoldingChoice.NONE`, makes a `Family` row and nothing else: an orphan's dozen
  NPC relatives need no organization (ADR-0268: standing is expressed through organization
  mechanisms, so a family with none needs none). A template, a holding, or a kind that styles
  as a house builds the organization through `build_family_org`; `CREATE` then plants a
  domain and title under `parent_title` held by the new house (`plant_rung`), `VACANT` assigns
  the unclaimed `parent_title` to it (`assign_holder`), and `holder` becomes the title's
  personal holder (`set_personal_holder`) and, if not yet of the family, its head.
- `found_organization(*, family, template, created_by)`: `build_family_org` with
  `existing_family`, for the day a family with people takes standing.
- `create_kin(*, family, name, tier, gender, age, created_by)`: `create_person` plus a BORN
  membership; needs no organization and no relation. `link_kin(*, node, other, link,
  union_kind, is_public_record)`: `KinLink.PARENT`/`CHILD` write a `ParentageEdge`, `SPOUSE` a
  `Union` both families' trees read, with a MARRIED_IN membership when the kind confers
  wedlock. `correct_parentage(*, edge, new_parent)` replaces an edge and keeps its kind,
  record, truth and secret; nobody is ever deleted from this surface.
- `set_life_status(*, node, status, record_accurate, obituary)`: `LifeStatus.ALIVE`/`RIP`/
  `MISSING` writes `is_deceased` and `is_missing`; `believed_deceased` equals the truth when
  the record is accurate and its inverse otherwise; `obituary` is what the record says of a
  death, true or not, and is public by nature (the kinship node dict carries it for every
  viewer). A player character's death is recorded from play, never here.
- `promote_kin(*, node, tier, gm_account)`: tier only rises, PC is never set; at SHEETED
  with no sheet, `mint_story_npc` (a Story NPC on the NPC shelf; never `mint_gm_character`,
  which mints the staffer's own OOC character) then `attach_sheet`. `attach_sheet(*, node,
  sheet)`: a sheet on a player shelf makes the node a PC (through `claim_appable_node` when
  appable), any other sheet makes it SHEETED. `set_appable(*, node, appable, age_min, age_max,
  allowed_genders, name_locked)`; `set_personal_holder(*, title, node)` (a member of the holding
  house's family on record, or the wedded spouse of one, #5017: the Almanach spouse link
  writes a married-in membership only for the picked person into the page's family, and the
  admin's Spouses section writes none, so the rule reads the open marriage too).
- The crime ladder's authoring (`turf_services.claim_ward`, `add_gang`;
  `crew_slots.open_crew_slot`): a ward or city held outright at full grip, never a flip; a gang
  as an organization of the gang type under the family with its oath and its neighborhood; a
  crew slot on outdoor rooms. This is #4081, folded in.

**Reads** (`almanach_pages.py`, plain dicts): `front_rolls(q)` (Noble: realms with ladder
counts, or matching houses; Crime: cities with family, gang and crew-slot counts, or matching
crime families; Commoner: families with no organization or whose organization holds neither a
title nor turf), `search(q)` (people, families, organizations, titles; nothing under two
characters), `person_document`, `rung_document`, `family_document` (works with no
organization), and the chapters the house document grows: `books_for` (income per week,
uncollected, treasury, from `OrgIncomeStream` and `OrganizationTreasury`; the full ledger is
#4243), `forces_for` (`MilitaryUnit` by owner plus `DomainGarrisonPost`), `openings_for`
(appable kin, open household posts, vacant seats sworn beneath), `turf_for` (`None` for a
house holding no turf).

**Actions** (`actions/definitions/almanach.py`, staff-only): `almanach_create_family`,
`almanach_found_organization`, `almanach_create_kin`, `almanach_link_kin`,
`almanach_correct_kin`, `almanach_set_status`, `almanach_promote_kin`, `almanach_set_appable`,
`almanach_attach_sheet`, `almanach_set_holder`, `almanach_claim_ward`, `almanach_add_gang`,
`almanach_open_crew_slot`, `almanach_edit_person` (plain fields; a PC's name is refused).

**API**, all `IsAuthenticated, IsAdminUser`: `GET /api/almanach/people/{id}/document/`,
`titles/{id}/document/`, `families/{id}/document/`, `front/?q=`, `search/?q=`, and the
catalogs the create forms read: `kinds/`, `templates/?realm=&kind=`, `union-kinds/?realm=`.

**Words follow the code** (ADR-4239): a Title is the rung, a Domain is its land, a Holding is
one work on a domain, Vassals are the rungs beneath; the person who holds a title is its
holder, and "seat" means only a domain's seat barony. Staff pages show a kinsperson's tier as
0/1/2/3 and spelled long after the name (`NPC_TIER_NUMBER`/`NPC_TIER_LABEL`,
`houses/constants.py`): (Offscreen Reference), (Functionary NPC), (Standing NPC), (Sheeted
NPC); players never see a tier word (ADR-4209). The dead and the missing carry (RIP) and
(Missing) after the name in the muted color, never a strikethrough. Create Family for a noble
house carries its holding by default with None yet as the opt-out; a family with no title or
turf may be given a home (the domain its holdings stand on, `build_family_org`'s
`home_domain`), never automatically. Location on a domain's page is realm, tier and seat until
the map (#4242) links it into the Atlas.

### Land shapes

`LandShape` (`models.py`) is the authored catalog of what a demesne's ground looks like — Coast,
Reefs, Hills, Volcanic, Marsh, Forest. It carries `NaturalKeyMixin` (`name`) + `CreditedContent`
and is registered in `CONTENT_MODELS`, the same shape as `HoldingKind` above; it M2Ms onto
`Domain.land_shapes` and is picked via `describe_demesne`'s `land_shape_names`. Seeded
`authored_or_sample` style by `world.seeds.houses.seed_land_shapes()` (cluster `houses`),
independent of the demo realm's own existence.

# Character Secrets (#1334)

Hidden facts about a character — cover identities, crimes, private distinctions, secret
relationships (affairs, blackmail, an unclocked soultether). The privacy layer of the mystery
loop.

**Source:** `src/world/secrets/`
**Umbrella issue / design:** #1334

> **Build status:** Slices 1–3 built — content model + authoring (slice 1), **discovery**
> (slice 2: the held/partial-knowledge record + the SECRET clue-target), and the **secret-tab
> display** (slice 3: the known-secrets API + the React tab, locked layers shown as "Unknown").
> The **#1269 distinction migration** is built (see *Originating systems* below). The
> **act-anchor cross-link** (#1573 — a secret references the recorded act it is the truth behind:
> legend deed / mission deed / scene) is built (see *The act anchor* below).
> The **blackmail → leverage loop** (#1680) and scandal-driven minting (#1464) are built.
> Evidence clues for minted secrets, the consent-gated raw-`Interaction` link, the
> PersonaDiscovery subsumption, and the CG nudge are **later slices** of #1334.

---

## The core idea

Bio and story stay **fully public**. Sensitive information is *relocated* into Secrets that
must be earned, shared, and that carry consequences. The only privacy primitive is "this is a
secret, and here's who knows it." A `Secret` is the missing **fourth primitive** alongside
Distinction (permanent trait) / Condition (live state) / Resonance — a hidden FACT or
RELATIONSHIP, which is neither a trait nor a state.

## Models

### `Secret`
A hidden fact, anchored to a subject.

| Field | Purpose |
|---|---|
| `subject_sheet` | FK `CharacterSheet` — who the secret is about, **and its sole owner** |
| `subject_persona` | FK `Persona`, null, RESTRICT (#5403) — the face the secret is about when it was aimed at one (an accusation, a smear, a frame, the authorship fact a nullification mints, the truth a contained scandalous deed hides, the residue a task leaves on its handler). Null means the subject's PRIMARY face. Every reader asks `Secret.subject_face` / `subject_name` (or `about_face_q` in a query), never `subject_sheet.character`, so a secret about a mask never names the person under it |
| `level` | 1–4 (`SecretLevel`) — narrative weight + default share-scope. **Names are PLACEHOLDER** (spec §10 fork; values are load-bearing, labels are provisional) |
| `category` | FK `SecretCategory`, null — what it's about. **Null = Unknown** (first-class) |
| `consequences` | Text, blank = Unknown |
| `content` | The secret as narrated (player- or GM-authored prose) |
| `provenance` | `SecretProvenance` ∈ GM / action / player-flavor / **accusation** (#1825 — a player-authored false scandal, exempt from the player-flavor caps; see ADR-0114) |
| `author_persona` | FK `Persona`, null — the narrating persona (OOC attribution); null for GM |
| `legend_deed` | FK `societies.LegendEntry`, null — the public legend telling of the act this secret is the truth behind (#1573) |
| `mission_deed` | FK `missions.MissionDeedRecord`, null — the recorded mission act (#1573) |
| `scene` | FK `scenes.Scene`, null — the scene the act happened in (freeform/blackmail context) (#1573) |
| `subject_item_template` | FK `items.ItemTemplate`, null — the item kind this secret is about, if any (#2540 exact-pointer ruling). "Any of this kind" |
| `subject_item_instance` | FK `items.ItemInstance`, null, SET_NULL — narrows to "this exact one"; must be an instance of `subject_item_template` when both are set |

### `SecretCategory`
Staff-editable lookup (`SharedMemoryModel`) so the taxonomy grows without a migration. A
secret with no category reads as **Unknown**.

### `SecretKnowledge`
A character's held knowledge of a secret — roster-scoped (like `CharacterClue`, so knowledge
follows the character across players). Holding the row is the **fact** layer; `knows_category`
and `knows_consequences` are the **partial-knowledge layers** that unlock independently (and
monotonically — never re-hidden), so a secret's Unknown layers can persist per-knower even after
the fact is out.

## The load-bearing invariant — anchor scales with level

`Secret.clean` enforces it: **only Level-1 player-flavor secrets may be free-authored.** A
Level-1 flavor secret ("terrified of the color blue") has *no mechanical effect*, so whether
it's "true" is moot — there's nothing to be disappointed by. Anything heavier must be
**GM-authored** (canon) or **action-anchored** (minted by a mechanical action — true because it
happened). This is what structurally stops a player from free-writing a Dangerous-tier "I
killed a god" and having it read as canon. Provenance is *attribution*, not a trust-warning;
canonicity is read off author + anchor + level (a spectrum: GM-canon → action-anchored →
player-flavor).

**The `ACCUSATION` exception (#1825, ADR-0114).** A frame-job is a player-authored *false
scandal about someone else* that must carry real weight (mint heat/reputation like a true one
until disproven). So `ACCUSATION` is deliberately **exempt** from both `clean()` caps — it may
sit at any level and anchor to an *alleged* deed. Its abuse guard is not the model but the
**consent gate at the mint action** (`accusation_permitted` → the target's All Antagonism
consent group, #2170, #5412; Hostile is not read); NPCs are always frameable. Falsity stays emergent. Do not
widen the `PLAYER_FLAVOR` caps to catch it.

**The `PERSONAL_ENTRY` exception (#5381).** A like, a struggle or a goal its own player made a
rumor is a secret with provenance `PERSONAL_ENTRY`. The owner ruled (2026-12-05) that the
player picks which of the four levels the rumor is, so it is exempt from the level cap, and
only from that. It is about the player's own character and names no victim and no archetype,
so exposing it moves no reputation; whether a self-rated Dangerous rumor carries consequences
is deferred by the owner. Only `world.secrets.entry_visibility.set_entry_visibility` authors
one. See "Rumors of likes, struggles and goals" below.

## Services (`services.py`)

- `author_secret(...)` — author a secret, enforcing the invariant (raises `SecretError`).
  `subject_aware` (default `True`) controls whether the subject starts knowing this secret about
  themselves; `False` marks a subject-unaware truth (#2062, e.g. hidden parentage a Misbegotten
  hasn't discovered yet), excluded from the subject's own-secrets shelf until a
  `SecretKnowledge` grants it.
- `author_player_flavor_secret(...)` — the only *free* path a player may write: Level-1 flavor,
  attributed to their persona. CG's Whispers (#3621) use the same shape through
  `author_secret(provenance=PLAYER_FLAVOR, level=1)`: each line the player wrote becomes one
  such secret with a `SecretGossip` row seeded at the start room's own area (and climbed from
  there like any rumor, #4085), so the built gossip tier carries "rumors about the character"
  and no rumor model exists beside it.
- `mint_accusation(*, accuser_persona, subject_persona, content, level=1, ...)` (#1825) — the
  frame-job author path; thin over `author_secret` with `ACCUSATION` provenance. The first mint
  where subject ≠ actor; rejects self-framing, clamps to `ACCUSATION_MAX_LEVEL` (PLACEHOLDER).
  The accusation is about the face named (#5403): Bob's accusation of Alice's Grey Fox mask lists
  as "Grey Fox" on every surface (known-secrets list, Alice's own sheet, the tidings feed), its
  heat lands on the Grey Fox persona, and Alice's own tab (`?subject=<her sheet>`, which lists
  her PRIMARY face's secrets through `about_face_q`) never shows it. Accuse, smear, frame job and
  coerce may therefore name a face not worn now (none declares an input that needs the face worn).
- `has_leverage(*, holder_sheet, subject_persona)` (#1680, #5403) — leverage is over the face
  its founding secret is about (`subject_face`). Leverage from a secret about Alice reaches her
  own face; it reaches her mask only once the holder's `PersonaDiscovery` links the two
  (`world.scenes.services.same_face_for`, the rule `persona_answers_for` also uses). Read by
  `LeverageHeldPrerequisite` and `coerce_into_asset`. Blackmail's ammo check asks the same: the
  secret must be about the face the target wears now (or one discovered to be it).
- `accusation_permitted(*, framer_sheet, target_sheet) -> bool` (#1825) — the target-side consent
  gate (mirrors `steal_permitted`): NPC always frameable; a played target must have opened their
  All Antagonism group (`ANTAGONISM_CATEGORY_KEY`, #5412; it read Hostile before, which now carries
  its own open default for Intimidate). Enforced by `MintAccusationAction` (key `mint_accusation`, telnet `accuse
  <char> = <claim>`); the minted accusation then leaks/mints heat + reputation via the existing
  `expose_secret` / `accrue_heat` machinery like any scandal.
- `grant_secret_knowledge(*, roster_entry, secret, knows_category=False, knows_consequences=False)`
  — record that a character knows a secret, unlocking layers (idempotent, monotonic). The single
  entry point discovery surfaces call.
- `secret_known_to(secret, roster_entry)` — whether a character holds the fact of a secret.
- `set_secret_act_anchor(secret, *, legend_deed=None, mission_deed=None, scene=None)` — the sole
  mutator for the act anchor (#1573); sets the **complete** anchor state (a record not passed is
  cleared), validates via `clean` (an anchored secret can't be player-flavor). `author_secret`
  takes the same three optional anchors for mint-time anchoring.
- `secrets_explaining(*, roster_entry, legend_deed|mission_deed|scene)` — the "vice-versa"
  direction (#1573): the secrets a viewer **already knows** that are the truth behind a given
  record. Gated by `SecretKnowledge`, so the backlink never leaks an unearned secret's existence.

## Blackmail and leverage (#1680)

`Leverage` is a standing coercive hold, `holder_sheet → subject_sheet`, `founded_on` a `Secret`.
The `blackmail` social action (`BlackmailAction`) mints it on success (`mint_leverage`). It needs
ammunition: a secret the blackmailer knows about the target (`BlackmailAmmoPrerequisite`). Its
consent group is `blackmail`, under All Antagonism, open to everyone except the blacklist by
default. The hold is spent two ways:

- **`coerce`** (`CoerceAssetAction`, `assets.services.coerce_into_asset`) makes an NPC a
  `COERCION` `NPCAsset` of a chosen kind (informant, contact, personal favor). It refuses a target
  that answers for itself: a player character, or an NPC a staff account plays (#5439). An NPC a
  GM or Guide plays can be coerced (#4418). A played character is pressed with blackmail instead,
  where they answer.
- **`reveal_leveraged_secret`** exposes the secret to the societies of the face it is about and
  clears every `Leverage` founded on it.

A criminal accusation also raises pursuit heat, through the justice side
(`file_criminal_accusation`, see [justice.md](justice.md)).

## Staff authoring (#3266)

An omniscient staff surface, kept separate from the knowledge-scoped player read
(`KnownSecretViewSet`). `AuthoredSecretViewSet` at `/api/secrets/authored/` is gated by
`IsAdminUser` (not the player's IC scope) and pages 20 at a time (`AuthoredSecretPagination`):

- `GET /api/secrets/authored/?subject=<CharacterSheet pk>`: a subject's secrets, oldest first.
  `subject` is **required**; a request without it 400s instead of falling back to every secret
  in the game. (A `GET .../<id>/` detail route also exists via the mixin, but the frontend panel
  doesn't call it: list plus inline patch cover the flow.)
- `POST /api/secrets/authored/`: mint via `author_secret`. Provenance is fixed server-side,
  never client-supplied. Every row minted here is `SecretProvenance.GM_AUTHORED` with
  `author_persona=None` (an OOC GM voice, not a played persona), regardless of payload.
  `subject_aware` is the one authoring-specific kwarg exposed on this surface (default `True`).
- `PATCH /api/secrets/authored/<id>/`: edit `level`, `category`, `content`, `consequences`, and
  `subject_aware`. `subject_sheet` (and `subject_persona`, which this surface never writes) is immutable after mint (popped from the payload before
  assignment); `provenance` and the timestamps stay read-only. Re-validates via `full_clean()`
  on save, so the anchor-scales-with-level invariant still holds on edit: a raised
  `ValidationError` surfaces as a 400, not a silent write.
- `GET /api/secrets/authored/categories/`: the active `SecretCategory` lookup, for the authoring
  dialog's category picker.

The web surface is `StaffSecretsPanel` with `AuthorSecretDialog`, mounted for staff only on the
character sheet page.

**No delete, deliberately.** A secret is story data, potentially already partially known via
`SecretKnowledge`, gossiped, or cross-linked to an act anchor. Removing the row out from under
those references would corrupt state meant to be durable. Staff who need a secret gone correct
it in place (blank the content, retire the category) instead of deleting it; the ViewSet's
`http_method_names` omits `delete` entirely.

**No reputation payload, deliberately.** This surface only ever writes `Secret` itself.
`SecretVictim` (the #1429 relational reputation hit) and `archetypes` (the diffuse
philosophical-reputation M2M) stay off the API and admin-only. Authoring a secret's *fact* is
safe for staff self-serve; wiring its reputation consequences is a heavier edit with a wider
blast radius, better made deliberately in Django admin than exposed on a general authoring form.

## Hooks and truths at the table (#4397)

A **hook** is a top-level secret a character carries that a GM may build on: a creation pick's
secret (a distinction minted into one by `mint_distinction_secret`), a staff-written secret, a
line the player left. A **truth** is a second secret the GM writes under it, pointing at the
hook through `Secret.hook` (a nullable self-FK, `related_name="truths"`, one level only: a
truth never has truths, and a truth sits under one of its own subject's hooks, both enforced
in `Secret.clean`). A truth is minted `subject_aware=False` (`author_truth`, thin over
`author_secret`'s new `hook` kwarg), so the player keeps reading the hook ("dreams that
tell") on their own shelf while the truth ("the naga schemer sends them") reaches them only
through a `SecretKnowledge` grant, like any subject-unaware secret. A past life is a hook
until a GM makes it a truth.

**The read.** `GET /api/gm/tables/<table>/players/<sheet>/hooks/` (`GMTableViewSet.player_hooks`,
route name `gm:gm-table-player-hooks`) returns `TableHookSerializer` rows: `id`, `kind`
(the category name, or "Unknown"), `content`, `consequences`, `level`, `provenance`, `aware`
and `truths` (`TableTruthSerializer`). The hooks come from `hooks_for_subject` and the truths
from `truths_by_hook` in one query, handed to the serializer through its context, never a
`prefetch_related` onto the shared `Secret` rows (an idmapper prefetch cache left on one answers
every later reader with the first request's list).

**Who reads it.** `gm.services.may_read_table_hooks`: staff, or the GM who runs the table. A
member of the table is refused (403; the route shows what a subject does not know), and a
character with no active `GMTableMembership` at the table (`table_seats_sheet`, any of their
faces) is not found. Another GM does not see the table at all (the viewset's own scoping, 404).

**The write.** `POST` the same route with `{content, consequences?, level?, category?}` to add a
hook (`author_secret`, `GM_AUTHORED`, aware), or with `hook: <id>` to write a truth under one
(`author_truth`). The response is the hook with its truths. The frontend is the Hooks tab on
the table page (`frontend/src/tables/components/TableHooks.tsx`), mounted for the GM and staff.

Creation's own hook picks ("what you carry") arrive with the creation rework (#4395); until
then a character's hooks are the secrets creation and staff already write.

## Discovery (the clue loop)

Secrets are discovered through the existing investigation loop, not a parallel system. `Clue`
gained a `SECRET` `target_kind` + `target_secret` FK (#1334); `grant_clue_target` teaches the
secret's fact via `grant_secret_knowledge`, and `target_already_known` reflects held knowledge.
So a planted/searched SECRET clue grants the secret on acquisition exactly like a CODEX or RESCUE
clue.

## Display — the secret tab

`GET /api/secrets/known/?subject=<CharacterSheet pk>&viewer=<RosterEntry pk>` returns the secrets
the **active viewing character** holds about that subject (newest first), paginated. The
serializer renders each held secret with locked layers as **"Unknown"**: the fact (`content`)
always shows, but `category` / `consequences` read "Unknown" when the viewer hasn't unlocked that
layer *or* the secret leaves it unplaced. The frontend `SecretsTab` (a tab on
`CharacterSheetPage`) renders the list; Radix unmounts inactive tab content, so the query only
fires when the tab is opened.

> **IC scope invariant:** IC knowledge scopes to the **active character**, never the account.
> `KnownSecretViewSet` scopes to the tab's own character (`ActingPersonaMixin.acting_persona`,
> read from the `X-Character-ID` header, else the saved selection; #5593), so no request
> parameter can reach another account's knowledge; no acting character → no secrets, and a
> header naming a character the account doesn't play is a 403. The gossip and grievance
> endpoints read the acting character the same way. An alt knowing a secret never surfaces it while you play a different face.

### Telnet — `sheet/secret`

Secrets are a **section of the sheet**, not a standalone command — the same shape as the web
(the `SecretsTab` is a tab on `CharacterSheetPage`). The sheet is the character hub; `sheet/secret`
is its first telnet section (`commands/account/sheet_sections.py`, thin over the services):

- `sheet/secret` → your *own* secrets (`secrets_owned_by` — shown in full, no Unknown).
- `sheet/secret <character>` → secrets you know about them (`known_secrets_for`, locked layers
  rendered "Unknown"), scoped to your active (viewing) character.

The section and the web viewset share one query path (`known_secrets_for` / `secrets_owned_by`)
so they can't drift. Future sections (renown, relationships, society standings, covenant, magic)
join the same `sheet/<section>` registry.

## The act anchor — the truth behind a recorded act (#1573)

A secret can be **the hidden truth behind a recorded act** — Bob's "legendary duel" was actually a
cold murder. The act surfaces through several *records* — its public **legend telling**
(`legend_deed → societies.LegendEntry`), the mechanical **mission deed** (`mission_deed →
missions.MissionDeedRecord`), and/or the **scene** it happened in (`scene → scenes.Scene`) — but
these are **co-facets of one act**, so they live as three independent optional FKs on the **single
`Secret`**. The load-bearing rule: **one act = one secret**. It is never fragmented into a
secret-per-record — a knower holds *one* secret ("the duel was a murder"), and that one truth merely
has several **revelation vectors** (the records above) and several **consequence vectors** (legend
contradiction, criminal exposure, society disapproval — which ride the #1429 reputation payload,
not these links). Fragmenting would leave a player thinking they hold three secrets about one event.

`is_act_anchored` is true when any record is set; an anchored secret can never be `PLAYER_FLAVOR`
(it is evidenced — "true because it happened" — so it mints as `ACTION_ANCHORED`). Both directions
are navigable: forward (the secret tab shows "the truth behind …", web + telnet) and reverse
(`secrets_explaining` — from a record, the secrets a viewer already knows that explain it, gated by
`SecretKnowledge`).

**FK direction here reverses the back-reference pattern below — deliberately (see ADR-0062).** The
act records are reusable primitives in the `societies` / `missions` / foundational `scenes` apps;
the secret (the dependent consumer) points *at* them, so those apps never import `secrets`, and the
cardinality is right: **many secrets → one act**, and one act surfaces through several records. A
back-reference (`Scene.explaining_secret → Secret`) would force one secret per record *and* make the
foundational `scenes` app import the `secrets` consumer — both wrong.

## Originating systems — the back-reference pattern

A `Secret` is a **uniform free-text fact about one `subject_sheet`**; it carries no knowledge of
*which* system produced it. For systems **more specific than `secrets`** (e.g. distinctions), each
originating system holds a **back-reference FK pointing into `Secret`** — dependency flows
*specific → general*, so those consumers point in. The act anchor above is the deliberate exception
(the records are the *general* side there, so the FK lives on the secret — see ADR-0062); apart from
it, `Secret` has no `kind`/polymorphic-content discriminator, and the "different content types, one
ledger, one loop" goal (spec §6) is met by the back-reference, not by widening `Secret`.

### Distinctions (#1269/#1334) — built

A sensitive distinction is **relocated** into a Secret rather than carrying a public/private flag:

- `Distinction` (kind): `secret_by_default` + `default_secret_level` — taking such a kind
  (criminal / scandalous) auto-mints a Secret at finalize (`character_creation/services.py`).
- `CharacterDistinction.secret` → `ForeignKey(Secret, SET_NULL)` (a one-to-one until #4528).
  **Its presence *is* the secret-state** (`CharacterDistinction.is_secret`); there is no
  separate boolean to drift. One secret holds any number of the subject's distinctions
  (`secret.distinctions`); a distinction sits in at most one. The old `DistinctionVisibility`
  enum, `default_visibility`, and `visibility_override` are gone.
- Services: `world.distinctions.services.mint_distinction_secret` / `clear_distinction_secret`
  (the single minting authority; a player self-gate passes `PLAYER_FLAVOR` + level 1; clearing
  deletes the Secret only when it holds no other distinction and no truth) and
  `set_secret_distinctions(secret, chosen)` (#4528): the staff picker, driven from the
  secret's side on the Secret admin (`SecretAdminForm.distinctions`, the subject's held
  distinctions as checkboxes), links the ticked rows (private) and frees the rest (public);
  it never deletes the secret.
- Links a secret carries beyond its subject (#4528, staff-set, on `AuthoredSecretSerializer`
  only, never on the knowledge-scoped shape): `Secret.about_persona` (who the secret is about
  when not the subject: the demon behind a voice, the familiar, the person) and
  `Secret.story` (the fourth act anchor, the story the truth belongs to; `Story.anchored_secrets`).
- Display: the profile distinctions section shows only **non-secret** distinctions to
  non-privileged viewers (`_build_distinctions`); a relocated one drops off that public list and
  surfaces on the **secret tab** once learned, through the ordinary `SecretKnowledge` loop. The
  `DistinctionEntry` payload exposes `is_secret` (not `visibility`).

## Reputation consequences — the reveal bridge (#1429)

A secret is an **unrevealed fact**; revealing it feeds the existing renown/reputation engine
(`world/societies/`). `expose_secret(secret, *, societies)` (the reveal→reputation bridge) fires
two channels, one-shot:

- **Diffuse / philosophical.** The secret's `archetypes` (M2M → `societies.PhilosophicalArchetype`)
  are dot-producted against each newly-exposed society's principles — so the *same* fact reads
  positive to an ambition-prizing society and negative to a pious one. Tracked per society via
  `Secret.societies_exposed` so re-exposure never double-fires. Reuses
  `societies.renown.apply_archetype_society_reputation`.
- **Relational / targeted.** A `SecretVictim` names an entity directly harmed; on first exposure
  it takes a hit **independent of its philosophy** (an org that prizes cunning still turns on you
  for killing its head). **Organization** victims get an `OrganizationReputation` delta
  (`severity`, or the level default from `DEFAULT_VICTIM_SEVERITY_BY_LEVEL`) via
  `societies.renown.bump_organization_reputation` — the first gameplay writer of org reputation.
  Exposure and reversal each leave an `OrganizationReputationEvent` citing the secret
  (`SECRET_EXPOSED` / `SECRET_REVERSED`, #4448).
  **Producers (#4448):** staff add victims on the Secret admin page (`SecretVictimInline`:
  organization or persona, no `severity`, so the reaction size is always the level default), and
  a spy job's residue secret names the job's target (`tasking.spy_payouts._name_residue_victim`
  via `secrets.services.add_secret_victim`): an organization target, a domain target's owning
  organization, or a person target. The issuing organization is never its own victim.
  **Named-organization producers (#4473):** a harmed organization that a deed names covertly
  (`only_if_exposed`), or whose act the scene's reach check contained or kept private, becomes a
  victim on a secret about the actor (`societies.named_organizations`): the contained secret copies
  the deed's harmed organizations at the level default, a new secret carries each victim's
  `severity` (the size the act carried) at the largest level whose default fits.
  `add_secret_victim` takes the optional `severity` for this.

**Persona victims — the victim decides.** A persona victim's effect is **never auto-applied**
(the relationship system is consent-gated and player-driven). Instead, when the victim *learns
the secret* — through personal discovery / sharing / a confession, or because it went **public**
(public knowledge reaches the victim too) — they are **prompted** to decide a relationship effect
of their own toward the perpetrator via the normal relationship flow (`register_grievance`). The
hook lives in `grant_secret_knowledge` (the single point a character learns a secret): on first
learn, if the learner is a registered `SecretVictim.persona` **and** the character is run by an
account (`roster.selectors.get_account_for_character`), a `NarrativeMessage` prompts them — it
carries **the now-known secret's own text** followed by the response prompt. NPC victims have no
one to decide, so nothing fires. `expose_secret` grants PC victims the knowledge so the same hook
prompts them when the secret goes public. *(The web should route this prompt straight to the
grievance widget with a link to the secret rather than showing the telnet `+grievance` line — an
FE follow-up.)*

**Registering the grievance (web + telnet).** The victim's chosen response is a
`relationships.GrievanceOption` (an authored preset: label + negative track + points) or a custom
value, applied as a one-sided capstone toward the perpetrator. `register_secret_grievance(*,
roster_entry, secret, option | custom)` is the shared seam (validates victimhood + that they've
learned it, then calls `relationships.register_grievance`). **One-shot:** a `SecretGrievance` row
(unique per `secret` + `victim_sheet`) records the answer, so a second attempt is rejected and the
secret drops off the menu / `can_grieve` flag — no stacking grudges. The **web** path: the
known-secret tab flags `can_grieve` (victim **and** not-yet-grieved), and a `GrievancePrompt` (the
four presets) posts to `/api/secrets/grievance/`; `/api/secrets/grievance-options/` lists the menu.
The **telnet** path: `+grievance` (`commands/social/grievance.py`) — both converge on the one service.

Reputation attaches to the subject's **primary persona** (only established/primary identities
accrue reputation). A custom-value field in the web prompt, the `magnitude`/fame axis, org-level
diffuse interpretation, the *exposure trigger* (how individual `SecretKnowledge` propagates to
society-level exposure — the gossip slice), enforcement (wanted/blood-feud conditions,
hostile-territory consequences), and propaganda (granular re-framing of the diffuse reading) are
**later slices** of the #1429 sub-epic.

## Gossip — the casual tier that climbs the map (#1572, #4085)

The **lowest** tier of the discovery ladder: a Level-1 secret can spread as **gossip** without the
full clue loop. Distinct from `tidings` (#1450, which surfaces *formally* `expose_secret`'d
scandals) — gossip is the **pre-exposure, skill-gated** tier, modelled as a **decaying "heat"**
with a **reach** (`SecretGossip`, per `(secret, area)` where `area` is the highest area the rumor
has climbed to). There is no fixed boundary and no "region" rung:

- A plant starts a rumor at the hub room's own area.
- `climb_gossip` moves it to the parent each time its heat meets that level's
  `GOSSIP_CLIMB_THRESHOLDS` entry (placeholder numbers, keyed by `AreaLevel` so skipped rungs
  do not matter), merging with a row already there, so one secret has one row per reach.
- Every hub inside the reach hears it (seek, `heat_for`, the public echo all read every rumor
  whose reach contains the room, via `areas.services.containing_areas`, a parent walk).
- A reach never descends: decay fades heat, only suppression to 0 ends the rumor.

- **Gate:** the Gossip *specialization* (≥1) drives the check (charm + Persuasion + Gossip, the
  seeded `Gossip` CheckType — needs #1688's spec-in-checks engine) and you must stand in a
  **`RoomProfile.is_social_hub`** room (the #1572 hub flag; owner-upgradeable amplifiers are #1694).
- **Three actions** (`world/secrets/gossip.py`, all Gossip checks): **`plant_gossip`** (a holder
  spreads a secret → `heat += 2` special / `+1` regular, by anyone, no cap), **`seek_gossip`** (roll
  to surface a `heat ≥ 1` secret you don't hold, weighted by heat → **fact-only** grant),
  **`suppress_gossip`** (lower heat — the only path back to 0). `heat = 0` = not findable; once
  gossiped it lingers at the floor.
- **Decay:** `gossip_decay_tick` (daily `game_clock` task) drops heat by 1 toward `GOSSIP_DECAY_FLOOR`, in the table and on the rows held in memory (`core.identity_map.copy_column_onto_held_rows`).
- **Authoring guardrail:** you spread only secrets you **hold** (or that are **about you**) — no
  authoring gossip about others.
- **Public threshold:** at `heat ≥ GOSSIP_PUBLIC_THRESHOLD` the gossip goes **public** (one-shot):
  ambient **room-arrival echo** at the hubs inside the reach (`Room._echo_public_gossip`) **and**
  `expose_secret` to the **societies of the area reached** — bridging this casual tier into the
  formal reputation/`tidings` engine. All magnitudes are PLACEHOLDER.
- **Telnet:** `gossip` (`commands/social/gossip.py`) — `gossip` (list), `gossip seek`, `gossip plant
  <#>`, `gossip suppress <#>`, `gossip smear <char> = <claim>`. The reserved `gossip` verb.

## Rumors of likes, struggles and goals (#5381)

`world/secrets/entry_visibility.py` is the one home of who can see a like, a struggle
(`quirks.Quirk`) or a goal (`goals.CharacterGoal`). It lives here because both use it and it
carries the link to `Secret`. Full detail is in `docs/systems/quirks.md`; the parts that
touch this system:

- `VisibleEntry` is the abstract base both models take four columns from (`visibility`,
  `is_shareable`, `public_reach`, `rumor_secret`). `EntryVisibility` and `PublicReach` are in
  `constants.py`, and so are the three rows of `EntryNames` that hold what a like, a
  struggle and a goal are called (ADR-5381-I; `docs/systems/quirks.md` "What each kind is
  called"). They are here so the general packages that name a kind can read them without
  importing quirks. `PublicReach` (rumor or well known) is not a rumor's Reach
  (`SecretGossip.area`).
- A rumor is a `PERSONAL_ENTRY` secret about the character at the level the player chose.
  `set_entry_visibility` authors it, rewrites its level and text in place while the entry
  stays a rumor (so knowledge of it is kept), and lets go of it when the entry is made
  private or well known.
- A level 1 rumor is seeded by `gossip.seed_gossip(secret, room=, heat=)`: a row at the
  room's own area with `PLAYER_RUMOR_SEED_HEAT` (5, shared with a Whispers line from character
  creation), climbing like any rumor, with no roll. Nothing is seeded for a secret already
  being gossiped. A rumor moved above level 1 loses its gossip rows.
- Letting go (`release_rumor_secret`) follows `clear_distinction_secret`: the secret is
  deleted with its knowledge and gossip rows unless a held distinction, a GM's truth,
  another character's leverage or a clue stands on it. There is no general "retire a secret"
  service.
- `entries_shown_to_others` is the read rule: a well known entry to everyone, a rumor to a
  viewer whose own character holds `SecretKnowledge` of its secret, a private entry to
  nobody else.

## Accusation counter-play — the secrets-side verbs (#1825)

The offense/defense pair riding this app (the justice side — evidence, frame jobs,
nullification, denounce, case file — is in `docs/systems/justice.md`):

- **Smear** (`gossip.plant_smear` / `SmearAction` `smear_accusation` / `gossip smear`): the
  one-move L1 tier: one Gossip roll gates hub + skill + the target's All Antagonism consent,
  mints the ACCUSATION secret, seeds its heat at the hub's area, and plants the counter-clue
  in the hubs of that reach (`clues.create_accusation_counter_clue(secret, area=...,
  level=...)`; the clue stores the smearer's level plus the roll's tier minus one, #5405 — the
  cost-to-mint ↔ difficulty-to-disprove dial). A miss mints nothing.
- **Refute** (`gossip.refute_accusation` / `RefuteAccusationAction` / `accuse/refute`,
  `AccusationRebuttal`): the **consentless defense** (Tom/Bob/Fred rule) — anyone holding
  knowledge of an ACCUSATION may attack its credibility at a hub; a check that is Normal at
  the author's level (the refuter's scene's level when no author is known), harder for each
  grade of the charge above the first (#5405);
  success applies a **partial** compensating reversal via `reverse_secret_exposure`
  (nullification is the full clear). One attempt per refuter, success or failure.
- **`reverse_secret_exposure(secret, *, numerator, denominator)`**: the compensating-bump
  seam refutation (partial) and justice's nullification (full) share — re-derives both
  exposure channels (diffuse via `societies.compute_archetype_society_delta`, relational
  org-victim severities) against `societies_exposed` and bumps the negation. NOT
  idempotent; callers own the once-only guard.
- Public hub seams: `hub_area_for(room)` / `societies_for_area(area)` (consumed by
  justice's denounce); `heat_for(secret, room=...)` for the surfaces.

## Boundary with Codex

Cut on **authorship**, not topic. **Codex** = canon lore (subjects, history, world) authored
under lore authority — scarce, reviewed. **Secret** = a hidden, earned, consequential fact
about a concrete entity — self-serve. They share one substrate: the knowledge ledger + the
clue/discovery loop (`world/clues/`). The same entity can have both (an artifact's lore in
Codex, its hidden command-word as a Secret), cross-linked. Decision rule: *"Is this
canon-true-about-the-world (Codex), or a hidden fact about a specific entity with a keeper and
consequences (Secret)?"*

## Planned integration points (later slices)

Each adopts the same **back-reference** pattern as distinctions (the originating system holds the
FK into `Secret`; `Secret` stays uniform):

- **Action-anchored minting — BUILT for scandals (#1464, ADR-0082):** the scandal reach fork
  (`world/societies/scandal.py::route_deed_reach`; its containment check is Normal at the level
  of the roller's scene, harder for each witness, #5405) mints a contained Secret at scene-deed birth
  when a scandalous act stays private or the containment check holds — `ACTION_ANCHORED`
  provenance, `legend_deed`+`scene` anchors, archetypes copied so a later `expose_secret` fires
  the same reputation math the leak would have. Level scales with how badly the act reads
  (PLACEHOLDER floors). Evidence clues remain a later slice.
- **Deeds — BUILT (#1573):** a Secret cross-links to the act it's the truth behind via
  `legend_deed` / `mission_deed` (and `scene`) — one act, two tellings (public embellished deed
  vs. private true secret); earning the secret recontextualizes the legend. See *The act anchor*
  above. The FK reverses the back-reference pattern (ADR-0062).
- **Blackmail scene link (follow-up):** the act anchor's `scene` link carries a blackmailer-authored
  summary (in `content`) for comfort/context; a **direct raw-`Interaction` link** is the next
  slice and is **gated by the blackmailee's OOC approval** (out-of-context raw RP is uncomfortable
  and would push players to over-flag private scenes). The leverage mechanic itself is built.
- **Scenes:** `PersonaDiscovery` (a wired persona-link system) folds into a Secret it points at —
  reconciling its two-identity shape with the single-owner invariant is its own design slice, and
  it overlaps TehomCD's appearance/identity work (#1107).
- **Tehom boundary:** soul/tether/sineater marker known-ness surfaces *via* Secrets (reference,
  not replacement).

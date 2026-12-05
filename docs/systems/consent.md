# Consent System

OOC visibility groups for player-controlled content sharing, and per-category social
consent preferences gating which social actions a character may receive (#1141).

**Source:** `src/world/consent/`
**API prefix:** `/api/consent/`

---

## Enums

```python
# VisibilityMixin.VisibilityMode (TextChoices) — in world.consent.models:
# PUBLIC     - Everyone can see
# PRIVATE    - No one can see (except owner, handled by caller)
# CHARACTERS - Only specified tenures
# GROUPS     - Only members of specified consent groups

# ConsentMode (TextChoices) — in world.consent.constants (#1698):
# EVERYONE          - Any actor may use this category against the owner (default)
# ALL_BUT_BLACKLIST - Anyone EXCEPT tenures on the SocialConsentBlacklist for this category
# FRIENDS_WHITELIST - Only OOC friends (scenes.Friendship) + tenures on the whitelist
# RIVALS            - Only characters holding a MUTUAL hostile relationship label with the
#                     owner (world.relationships.services.mutual_hostile, #3957) + tenures on
#                     the whitelist (double opt-in in effect: each side must hold its own
#                     unended HOSTILE-valence label toward the other, Clandestine or Public,
#                     declared under a still-open tenure)
# ALLOWLIST         - Only tenures on the SocialConsentWhitelist (strict; friendship/mutual
#                     hostile labels alone is not enough)
# ASK               - Anyone may offer and the target answers each time (#4187). Offered only
#                     by a category whose asks_before_acting is set (a makeover); on any other
#                     category it reads as EVERYONE, since every social-action category already
#                     prompts the target for a permitted actor.

# ConsentOutcome (TextChoices) — in world.consent.constants (#4187):
# ALLOW / ASK / REFUSE - what consent_outcome() lets the actor do; consent_blocks_targeting()
#                        is REFUSE alone.
```

---

## Models

### Consent Groups (OOC visibility)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ConsentGroup` | Custom group created by a player for visibility purposes | `owner` (RosterTenure FK), `name`, `created_at` |
| `ConsentGroupMember` | Membership in a consent group | `group` FK, `tenure` (RosterTenure FK), `added_at` |

### Social Consent (#1141)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `SocialConsentCategory` | Staff-authored category for social action types (NaturalKey on `key`); forms a **tree** via `parent` (#2170) | `key` (slug), `name`, `description`, `display_order`, `parent` (self-FK, `SET_NULL`; `None` = root group), `default_mode` (ConsentMode — consulted **only on a root**; a non-root inherits its parent), `asks_before_acting` (bool, #4187 — the deed waits for the target's answer; see "Categories that ask before acting"), `refusable_from_npcs` (bool, default False, #4418: a player may refuse this kind of action from a played major NPC; inherited down the tree by `is_refusable_from_npcs()`). `ancestor_chain()` returns `[leaf, …, root]` (cycle-guarded) |
| `SocialConsentPreference` | Per-tenure opt-out for social action targeting (OneToOne on tenure) | `tenure` (RosterTenure FK), `allow_social_actions` (bool, default True) |
| `SocialConsentCategoryRule` | Per-category targeting mode on a preference | `preference` FK, `category` FK, `mode` (ConsentMode) |
| `SocialConsentWhitelist` | Explicit allow entry: allowed_tenure may target owner with social actions | `owner_tenure` FK, `allowed_tenure` FK, `category` FK, `added_at` |
| `SocialConsentBlacklist` (#1698) | Explicit antagonism bar: blocked_tenure may NOT target owner in this category (consulted under `ALL_BUT_BLACKLIST`). Weaker than a `scenes.Block`; the blocked party is never told. | `owner_tenure` FK, `blocked_tenure` FK, `category` FK, `added_at` |

**Friends (`FRIENDS_WHITELIST`):** the friend check reads `scenes.Friendship`
(`friend_services.is_friend`) — an OOC designation, category-independent, so an OOC friend
passes every category. The owner having friended the actor (`friender_tenure=owner`) admits
them; the reverse direction does not.

**Rivals (`RIVALS`, #2170/#3957):** the rival check reads
`world.relationships.services.mutual_hostile(owner_sheet, actor_sheet)` — a **mutual** hostile
relationship label: each side must hold its own unended, HOSTILE-valence `RelationshipLabel`
toward the other, at Clandestine or Public awareness, declared under a still-open tenure (both
sides' `CharacterRelationship` row must also be active). Double opt-in in effect (unlike
one-directional friendship): the mode lets a character open an antagonism category to the
people they hold a live mutual rivalry with, and no one is dragged into that category
one-sidedly by a single label. There is no dedicated rivalry-declaration surface — a
HOSTILE-valence label declared on the tie page (or telnet `relationship declare`,
`actions/definitions/relationships.py`'s `DeclareLabelAction`) IS the declaration; reciprocating
from the other side makes it mutual. (`scenes.Rivalry`, `RivalryViewSet`
(`/api/scenes/rivals/`), and the telnet `rival`/`unrival`/`rivals` commands were removed in
#3957 — the mutual-label predicate replaces the dedicated double-opt-in model entirely.)

**ActionTemplate link:** `ActionTemplate.consent_category` (nullable FK → `SocialConsentCategory`,
`on_delete=SET_NULL`) tags each social template with its category. A template with no
category (`consent_category=None`) has no settings to check beyond the master
`allow_social_actions` switch, which is why a contested social template (category social,
single target) with no category is refused against a player character, whoever acts (#5412,
below). Any other uncategorized template is gated only by the master switch.

### Visibility Mixin (abstract)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `VisibilityMixin` | Abstract mixin for models needing OOC visibility control | `visibility_mode`, `visible_to_tenures` (M2M RosterTenure), `visible_to_groups` (M2M ConsentGroup), `excluded_tenures` (M2M RosterTenure) |

**Design note:** Uses `RosterTenure` instead of `ObjectDB` because consent belongs to a
player's tenure with a character. If a character changes hands the new player does not
inherit the previous player's consent preferences.

---

**Played NPCs (#4418, ADR-4418).** A story NPC is not a player character whoever plays it, so
actions aimed at one never wait for consent (the NPC's player writes the response), and an
NPC has no consent settings of its own. When an NPC acts on a PC with a contested social
template (category social, single target), consent does not decide whether the PC
rolls: the PC always rolls `ActionTemplate.resist_check_type`. `refusable_from_npcs` decides
only whether they may also *refuse*. Set on `romantic` (seeded, and by migration `0251` on
production); every other category (manipulative, hostile, general) is resist-only: the
request stays PENDING until the PC picks an effort and DENY is refused on REST and telnet.
A template with no `consent_category` is refused for NPC initiators on PCs, so romance
cannot slip through as resist-only. Since #5412 the same missing category is refused for a
player character acting on a player character too ("That action can't be used on a player
character yet."): `_refuse_untagged_action_on_pc` in `world/scenes/action_services.py`, so a
missing group can never again let an action past a target's settings. Seduce was the one seeded
social template with no group; the seed now puts it in Romantic beside Flirt. A staff member
still sets the group on a database the seed does not reach (production), and until then Seduce
is refused against every player character there. Details in `docs/systems/scenes.md`. `commands/consent.py`
and the story-NPC checks in `coercion.py` and `charm_asset.py` read the same
`is_player_character` ruling.

## Default Category Set

Four canonical categories are seeded via `arx seed dev` (cluster `consent`):

| Key | Name | Templates |
|-----|------|-----------|
| `romantic` | Romantic | Flirt, Seduce (`refusable_from_npcs=True`, #4418; Seduce joined in #5412) |
| `hostile` | Hostile | Intimidate |
| `manipulative` | Manipulative | Deceive, Persuade |
| `general` | General | Perform, Entrance, Restore to Sense |
| `makeover` | Makeovers & Styling | (none: the item-use gate, `asks_before_acting=True`, default `ask`, #4187) |

Staff can add additional categories through the Django admin without code changes.

The `makeover` row **is** the setting for restyling another player's character: with no row,
every such makeover is refused. It is seeded for an empty database and named by the staff
dashboard's required-content sentinel (`web/admin/tuning/required_content.py`,
`makeover-social-consent-category`) when a populated database lacks it; a `RunPython` seed is
not an option (ADR-0013), so on production staff create it once in admin.

---

## Key Methods

### VisibilityMixin

```python
from world.consent.models import VisibilityMixin

# Check if viewer can see content controlled by this mixin
visible = my_instance.is_visible_to(viewer_tenure)

# Visibility rules (in priority order):
# 1. Excluded tenures are ALWAYS blocked (regardless of mode)
# 2. PUBLIC: Everyone can see
# 3. PRIVATE: No one can see (caller must handle owner check separately)
# 4. CHARACTERS: Only tenures in visible_to_tenures
# 5. GROUPS: Only tenures who are members of any group in visible_to_groups
```

### Social Consent Enforcement

The single-tenure gate decision lives in `world.consent.services.consent_blocks_targeting`
(#1909) — `actions.player_interface._tenure_blocks_actor` is now a thin delegator kept
only so existing callers (duels, tests) are untouched.

```python
from world.consent.services import consent_blocks_targeting, theft_category

# consent_blocks_targeting(*, owner_tenure, category, actor_tenure) -> bool
#   True if owner_tenure's consent excludes actor_tenure for category.
#   Resolution is HIERARCHICAL (#2170): the effective mode walks the category's
#   ancestor chain (nearest player rule wins, else the ROOT's default_mode) via
#   effective_consent_mode(). An absent preference row is NOT auto-allow — it
#   resolves to the root default too (only allow_social_actions is unique to the
#   pref row). Whitelist/blacklist are consulted anywhere on the chain (a parent
#   whitelist admits for children); friendship/rivalry are category-independent.
#   category=None (uncategorized) is gated only by the master switch. A contested
#   social template with no category never gets here for a PC target: it is refused
#   at request creation (#5412).

# effective_consent_mode(pref | None, category) -> str
#   Public helper for read surfaces (serializer / telnet) — the resolved
#   ConsentMode for (player, category) after tree inheritance.

# theft_category() -> SocialConsentCategory
#   Lazy seeded "theft" row (default_mode=ALLOWLIST — opt-in, default-deny),
#   deliberately its OWN root (not under All Antagonism) so the steal gate keeps
#   its strict default. Consulted by the physical-theft gate (flows.inventory.steal).
```

```python
# Internal functions (not for direct callers):
# _social_consent_exclusions(character, category) -> frozenset[int]
#   Returns persona IDs excluded from the social action target picker.
#   Checks all tenures in the character's current scene.
```

The picker sweep `_social_consent_exclusions` (backed by `_consent_excluded_persona_ids`)
**batches** its preference / category-rule / whitelist lookups across the whole participant
set — a bounded number of queries per sweep, independent of scene size (one tenure load, one
preference load, and when a `category` is set one category-rule load plus, when the actor has
a tenure, one whitelist/blacklist/friendship load each). It shares the per-tenure decision
logic with `consent_blocks_targeting` via `decide_consent_block` (spans all four modes;
#1698); keep new work on this path off any per-participant query loop (#1248).

**Divergence resolved (#2170):** the batched sweep now honors the tree/`default_mode` in
agreement with `consent_blocks_targeting` — it walks the same ancestor chain (rules +
whitelist/blacklist loaded across the whole chain in one query each) and resolves an
owner tenure with no preference row to the root default rather than auto-allow. This closes
the earlier #1909 divergence where the sweep was allow-only; a default-deny category no
longer needs to bypass the sweep.
A query-count regression test
(`actions/tests/test_social_consent_enforcement.py::SocialConsentExclusionsQueryBudgetTest`)
pins that the sweep stays constant in participant count.

Enforcement happens in `_target_spec_for_action()`: for a social `ActionTemplate` with no
registry action of its own that sets `target_kind` (Feed and Drain today),
`_social_consent_exclusions` is called with the template's `consent_category` and the
result is wired into `TargetFilters.excluded_persona_ids`. A contested social template with
no category also leaves out every player character in the scene (a story NPC stays listed),
because with no group no setting could apply (#5412).

**[BUILT, NOT WIRED] The exclusion list reaches no player.** Checked against the code in
#5412. A template whose registry action sets `target_kind` (Flirt, Seduce, Persuade,
Intimidate, Deceive and the rest, all built on `_SocialTemplateAction`) takes the early return
in `_target_spec_for_action` and gets fixed filters with an empty `excluded_persona_ids`. No
serializer (`TargetFiltersSerializer`), frontend code or dispatch check reads the field
either. So a target's Romantic setting does not yet hide them from a typed or clicked Flirt
or Seduce; the settings take effect today through the deny-and-blacklist write and the
master switch. Wiring the list, or a server-side check at request creation, is a separate
decision for the maintainer.

**Read-side exposure for registry actions (#1181).** Registry actions like `challenge`
carry no `ActionTemplate`, so they never appear in the available-actions list and get no
computed `TargetSpec`. For these, `PersonaSerializer.allow_social_actions` surfaces the
target's master switch (mirroring `_tenure_blocks_actor` with `category=None`, which is
gated only by `allow_social_actions`) so the scene UI can hide the affordance for opted-out
targets. The backend still enforces the full gate at dispatch — the serializer field is a
UX hint, not the authority.

---

## Categories that ask before acting (#4187)

`SocialConsentCategory.asks_before_acting` marks a category whose deed waits for the target's
answer (today: `makeover`). For such a category the decision is three-valued:

```python
from world.consent.services import consent_outcome
from world.consent.constants import ConsentOutcome

# consent_outcome(*, owner_tenure, category, actor_tenure) -> ConsentOutcome
#   Master switch off              -> REFUSE
#   actor on the chain's blacklist -> REFUSE   (whatever the mode)
#   actor on the chain's whitelist -> ALLOW    (whatever the mode: a trusted stylist)
#   mode ASK (the seeded default)  -> ASK      (an unknown actor with no tenure still asks)
#   mode EVERYONE                  -> ALLOW
#   mode ALLOWLIST                 -> REFUSE
#   any other mode                 -> the social-action yes/no decision
# For a category that does not ask: ALLOW / REFUSE exactly as consent_blocks_targeting()
# decided before; ASK on such a category reads as EVERYONE.
```

The Privacy page shows an asking category's row as **Ask me / Always allow / Never** (the
`ask` / `everyone` / `allowlist` modes under plain names, `frontend/src/consent/consentModes.ts`
`ASKING_MODE_ORDER`) and always shows both person lists; the rule serializer rejects `ask` on
a category that does not ask. What happens on ASK is the consumer's business: for makeovers it
is the `MakeoverConsentRequest` ask in `docs/systems/items.md`. See ADR-4187.

---

## Action-based write seam

All consent mutations route through the shared `dispatch_player_action()` seam, so the web, telnet,
and any future caller execute the same validation and service logic.

### Consent Actions (`src/actions/definitions/consent_preferences.py`)

| Action key | Wrapped service function | Purpose |
|------------|--------------------------|---------|
| `set_social_consent_preference` | `set_social_consent_preference()` | Toggle the master `allow_social_actions` switch for a tenure. |
| `set_social_consent_category_rule` | `set_social_consent_category_rule()` / `remove_social_consent_category_rule()` | Set a category to any `ConsentMode`; `default` clears the rule. |
| `add_social_consent_whitelist` | `add_social_consent_whitelist()` | Allow a specific tenure to target the owner in a restricted category. |
| `remove_social_consent_whitelist` | `remove_social_consent_whitelist()` | Remove a tenure from a category whitelist. |
| `add_social_consent_blacklist` (#1698) | `add_social_consent_blacklist()` | Bar a tenure from antagonizing the owner in a category (`ALL_BUT_BLACKLIST`). |
| `remove_social_consent_blacklist` (#1698) | `remove_social_consent_blacklist()` | Remove a tenure from a category antagonism blacklist. |

### Service functions (`src/world/consent/services.py`)

```python
from world.consent.services import (
    set_social_consent_preference,
    set_social_consent_category_rule,
    remove_social_consent_category_rule,
    add_social_consent_whitelist,
    remove_social_consent_whitelist,
    add_social_consent_blacklist,      # (#1698)
    remove_social_consent_blacklist,   # (#1698)
    get_social_consent_summary,
    consent_blocks_targeting,          # (#1909)
    theft_category,                    # (#1909)
)
```

`get_social_consent_summary()` is read-only; it supports the bare `consent`, `consent
whitelist list`, and `consent blacklist list` summaries by returning the preference, category
rules, and whitelist **and blacklist** entries for a tenure.

`consent_blocks_targeting()` / `theft_category()` (#1909) are not action-wrapped mutations —
they are the read-side single-tenure gate decision consumed by non-social-action callers
(the physical-theft gate in `flows.service_functions.inventory.steal_permitted`). See "Social
Consent Enforcement" above for the full contract.

---

## API Endpoints (`/api/consent/`)

| Endpoint | ViewSet | Auth | Notes |
|----------|---------|------|-------|
| `GET /api/consent/categories/` | `SocialConsentCategoryViewSet` | IsAuthenticated | Read-only; staff author via admin |
| `GET /api/consent/preferences/` | `SocialConsentPreferenceViewSet` | IsTenureOwner | Scoped to requesting player's tenures |
| `GET /api/consent/preferences/for-tenure/<id>/` | `SocialConsentPreferenceViewSet.for_tenure` | IsTenureOwner | Returns preference or synthesized default |
| `POST /api/consent/preferences/` | `SocialConsentPreferenceViewSet` | IsTenureOwner | Create preference for own tenure |
| `PATCH /api/consent/preferences/<id>/` | `SocialConsentPreferenceViewSet` | IsTenureOwner | Update master switch / allow_social_actions |
| `GET /api/consent/category-rules/` | `SocialConsentCategoryRuleViewSet` | IsTenureOwner | Scoped to requesting player's tenures |
| `POST /api/consent/category-rules/` | `SocialConsentCategoryRuleViewSet` | IsTenureOwner | Set per-category mode |
| `PATCH /api/consent/category-rules/<id>/` | `SocialConsentCategoryRuleViewSet` | IsTenureOwner | Update per-category consent mode |
| `DELETE /api/consent/category-rules/<id>/` | `SocialConsentCategoryRuleViewSet` | IsTenureOwner | Remove per-category rule (reverts to default) |
| `GET /api/consent/whitelist/` | `SocialConsentWhitelistViewSet` | IsTenureOwner | Scoped to owner_tenure's player |
| `POST /api/consent/whitelist/` | `SocialConsentWhitelistViewSet` | IsTenureOwner | Add whitelist entry |
| `DELETE /api/consent/whitelist/<id>/` | `SocialConsentWhitelistViewSet` | IsTenureOwner | Remove whitelist entry |
| `GET /api/consent/blacklist/` | `SocialConsentBlacklistViewSet` (#1698) | IsTenureOwner | Scoped to owner_tenure's player |
| `POST /api/consent/blacklist/` | `SocialConsentBlacklistViewSet` | IsTenureOwner | Add antagonism-blacklist entry (`blocked_tenure`) |
| `DELETE /api/consent/blacklist/<id>/` | `SocialConsentBlacklistViewSet` | IsTenureOwner | Remove antagonism-blacklist entry |

Permission class `IsTenureOwner` (`world/consent/permissions.py`) ensures a player can
only read/write consent rows for tenures they own. Write endpoints (POST/PATCH/DELETE) route
through the consent REGISTRY actions above via `dispatch_player_action()`; the ViewSet serializes
the resulting state.

---

## Frontend

The `frontend/src/consent/` module provides a **Privacy** tab at `/profile/privacy`
(`CategoryConsentRow` + `WhitelistManager`/`BlacklistManager`):

1. **Global switch** — master `allow_social_actions` toggle.
2. **Per-category rules** — one row per `SocialConsentCategory` with a mode selector spanning
   all `ConsentMode`s (Everyone / Everyone except blacklist / Friends + whitelist / Rivals +
   whitelist / Allowlist only); collapses when the global switch is off.
3. **Whitelist** — add/remove allowed tenures per category; shown under `ALLOWLIST`,
   `FRIENDS_WHITELIST`, **and** `RIVALS` (friends/mutual-rivals auto-pass, the whitelist is the
   extra-allow list).
4. **Blacklist** (#1698) — `BlacklistManager` (mirrors `WhitelistManager`, keyed on
   `blocked_tenure`); shown under `ALL_BUT_BLACKLIST`.

Query layer: `consent/api.ts` + `consent/queries.ts` carry the `fetch/add/removeBlacklist`
trio and `useBlacklist` / `useAddBlacklist` / `useRemoveBlacklist` (mirroring the whitelist
hooks). The **deny-and-blacklist** affordance lives on the scene consent prompt
(`scenes/components/ConsentPrompt.tsx` — a "Deny & block" button that sends
`blacklist_actor: true` through `respondToRequest`); the accept-side difficulty-grade picker
(`PLAUSIBILITY_BANDS`) predates #1698.

**A masked actor is never remembered (#4189, ADR-4189).** "Deny & block" and the makeover ask's
"Always let" / "Never from" write a list row only when the actor acts as themselves (a PRIMARY
persona). Under any other persona the deny or answer stands and no row is written, silently:
the lists are keyed by the real tenure and the Privacy page names it, so the row would unmask
the actor (`_blacklist_initiator_for_denier`, `makeover_requests._remember`).

---

## Telnet (`consent`)

`CmdConsent` (`src/commands/consent_preferences.py`) provides a namespaced telnet interface for
managing consent preferences. The command parses the leading subverb and dispatches the matching
REGISTRY action through `dispatch_player_action()` — the same seam the web uses.

| Command | Action | Notes |
|---------|--------|-------|
| `consent` | — | Show the caller's social-consent summary. |
| `consent modes` | — | Explain each mode (the `/api/consent-categories/modes/` guidance on telnet, #2170). |
| `consent on` | `set_social_consent_preference` | Allow all social actions. |
| `consent off` | `set_social_consent_preference` | Block all social actions. |
| `consent category <key>=<mode>` | `set_social_consent_category_rule` | `mode` is `everyone`, `whitelist`, `blacklist` (= ALL_BUT_BLACKLIST), `friends` (= FRIENDS_WHITELIST), `rivals` (= RIVALS, mutual hostile labels only — #3957), or `default` (clear the rule). |
| `consent whitelist add\|remove\|list …` | `add`/`remove_social_consent_whitelist` | People you always allow. |
| `consent blacklist add\|remove\|list …` (#1698) | `add`/`remove_social_consent_blacklist` | People barred under `blacklist` mode. |

---

## Factories / Seed Helpers

```python
from world.consent.factories import (
    make_default_categories,    # -> dict[str, SocialConsentCategory] (all four)
    make_romantic_category,     # -> SocialConsentCategory
    make_hostile_category,
    make_manipulative_category,
    make_general_category,
    SocialConsentCategoryFactory,   # generic sequence-based factory
    SocialConsentPreferenceFactory,
    SocialConsentCategoryRuleFactory,
    SocialConsentWhitelistFactory,
    SocialConsentBlacklistFactory,  # (#1698)
)

# Seed all four default categories (idempotent):
categories = make_default_categories()  # {"romantic": ..., "hostile": ..., ...}
```

The production seed path is `world.seeds.consent.seed_social_consent_categories()`,
registered as the `"consent"` cluster in `world/seeds/clusters.py` and run by
`arx seed dev`.

---

## Consent Overhaul (#1698)

Three behaviours built on the four-mode consent core:

- **Graded DENY→blacklist.** `respond_to_action_request` / `respond_to_action_target`
  (`world/scenes/action_services.py`) take `blacklist_actor: bool`; on DENY they add the
  initiator to the denier's antagonism blacklist for the action's category (no-op when the
  action has no category or a tenure can't be resolved). Web: `ConsentResponseSerializer.
  blacklist_actor`; telnet: `deny/blacklist`. The difficulty grade a defender may attach on
  ACCEPT (`respond_*(difficulty=…)`) is surfaced on telnet via `accept/<difficulty>` switches
  (`trivial|easy|normal|hard|daunting|harrowing`) to parity the web.

- **PvP opt-out = duel-start gate.** PvP initiation is structurally limited (a PC side vs an
  NPC side, no casual two-sided PC fights), so the *only* PvP-consent case enforced is the
  duel challenge: you cannot start a duel with someone who has opted out or blocked you.
  `ChallengeAction` (`actions/definitions/duels.py`) already refused opted-out targets via
  `_consent_blocked` (master switch → `_tenure_blocks_actor(..., category=None)`); #1698 adds
  the `scenes.Block` check (`block_services.sheet_blocked_for_viewer`, either direction) so a
  block also bars the challenge. The refusal message is vague (never reveals the block or its
  direction — the anti-derivation invariant). There is deliberately no general hostile-cast
  consent gate.

- **Good-sport kudos curve.** `grant_social_engagement_kudos`
  (`world/progression/services/engagement.py`) converts the week's good-sport acceptances
  (`WeeklySocialEngagement.engagement_events`) into kudos on a diminishing-chance curve: the
  first point of the week is guaranteed, each further point rolls at 80/60/40/20/10%-floor
  indexed by points already banked, capped at 10/week (across all antagonists, not per pair),
  silent.

---

## Integration Points

- **ActionTemplate** (`src/actions/models/action_templates.py`): `consent_category`
  nullable FK — staff tag social templates; enforcement reads it in `player_interface.py`.
- **player_interface.py** (`src/actions/`): `_tenure_blocks_actor` / `_social_consent_exclusions`
  enforce per-category rules when building the social action target spec.
- **Roster** (`RosterTenure`): consent ownership; `VisibilityMixin` and all preference
  models use tenure rather than ObjectDB.
- **Codex** (`CodexTeachingOffer`): uses `VisibilityMixin` for offer visibility control.
- **Seed loader** (`arx seed dev`): `"consent"` cluster seeds default categories and tags
  ActionTemplates.

---

## Admin

- `SocialConsentCategoryAdmin` — list/search categories; `display_order` is editable inline.
- `SocialConsentPreferenceAdmin` — per-tenure master switch; inline `SocialConsentCategoryRule`
  editing.
- `SocialConsentWhitelistAdmin` — whitelist entries; `raw_id_fields` for both tenures and
  category.
- `SocialConsentBlacklistAdmin` (#1698) — antagonism-blacklist entries; `raw_id_fields` for
  both tenures and category. Staff triage surface.
- `ConsentGroupAdmin` — group management with inline member editing, shows member count.
  Search by group name or owner's character name.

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
# EVERYONE          - Any actor may use this category against the owner (default), except a
#                     tenure on the SocialConsentBlacklist for this category (a blacklist row
#                     refuses in every mode, #5412)
# ALL_BUT_BLACKLIST - Anyone EXCEPT tenures on the SocialConsentBlacklist for this category.
#                     Since #5412 this behaves as EVERYONE does; the picker keeps both names.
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
| `SocialConsentCategory` | Staff-authored category for social action types (NaturalKey on `key`); forms a **tree** via `parent` (#2170) | `key` (slug), `name`, `description`, `display_order`, `parent` (self-FK, `SET_NULL`; `None` = root group), `default_mode` (ConsentMode: what a player who set no rule on the group or on any group above it gets; since #5412 a group under a parent uses its **own** default, not the root's), `asks_before_acting` (bool, #4187: the deed waits for the target's answer; see "Categories that ask before acting"), `refusable_from_npcs` (bool, default False, #4418: a player may refuse this kind of action from a played major NPC; inherited down the tree by `is_refusable_from_npcs()`). `ancestor_chain()` returns `[leaf, …, root]` (cycle-guarded) |
| `SocialConsentPreference` | Per-tenure opt-out for social action targeting (OneToOne on tenure) | `tenure` (RosterTenure FK), `allow_social_actions` (bool, default True) |
| `SocialConsentCategoryRule` | Per-category targeting mode on a preference | `preference` FK, `category` FK, `mode` (ConsentMode) |
| `SocialConsentWhitelist` | Explicit allow entry: the named face of allowed_tenure may target owner with social actions, that face alone (#5403, ADR-5403-E) | `owner_tenure` FK, `allowed_tenure` FK, `allowed_persona` FK (null once the face is removed), `allowed_face_name`, `category` FK, `added_at` |
| `SocialConsentBlacklist` (#1698) | Explicit antagonism bar: the player behind blocked_tenure may NOT target owner in this category or any group beneath it, under any face (#5403, ADR-5403-E). Since #5412 a row refuses in every mode, ahead of the whitelist and friendship. Weaker than a `scenes.Block`; the blocked party is never told. | `owner_tenure` FK, `blocked_tenure` FK, `blocked_persona` FK (null once the face is removed), `blocked_face_name`, `category` FK, `added_at` |

**Friends (`FRIENDS_WHITELIST`):** the friend check reads `scenes.Friendship`
(`friend_services.is_friend`) — an OOC designation, category-independent, so an OOC friend
passes every category. A row names a tenure and one face (`friend_persona`,
`friend_face_name`), and counts for that face alone (#5403, ADR-5403-E); a character sheet's
friends-only sections and the login alerts read the same rows. The owner having friended the actor (`friender_tenure=owner`) admits
them; the reverse direction does not.

**Rivals (`RIVALS`, #2170/#3957):** the rival check reads
`world.relationships.services.mutual_hostile(owner_sheet, actor_sheet)` — a **mutual** hostile
relationship label: each side must hold its own unended, HOSTILE-valence `RelationshipLabel`
toward the other, at Clandestine or Public awareness, declared under a still-open tenure (both
sides' `CharacterRelationship` row must also be active). The two sides are between the faces
the two show, or faces each has discovered are the same person (#5403). Double opt-in in effect (unlike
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
single target) with no category is closed against a player character, whoever acts (#5412):
the request refuses it with "That action can't be used on a player character yet." and the
persona menu does not list it. Any other uncategorized template is gated only by the master
switch.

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
NPC has no consent settings of its own. **The one exception is a story NPC that a staff account
holds (#5439, ADR-5439).** Previously it took every action at once like any other story NPC.
Now it answers for itself as a player character does: a request aimed at it stays PENDING for
the staff member, who accepts or denies it and picks the difficulty and resist effort, and its
consent settings (group modes, blacklist, master switch) are read from the NPC's own tenure.
`answers_for_itself(sheet)` (`world/roster/services/activity.py`) is the test: a player
character, or a story NPC whose `current_player_of` (the borrower of its active loan, or else
its tenure holder) has `is_staff`. It does not depend on being connected. Lending the NPC to a
GM or a Guide ends the protection and taking it back restores it. The same test gates feeding
and draining, charm and coercion into an asset, send away, a held nudge
(`needs_consent_hold`) and the anima ritual partner check. It is the target's question only:
a staff-held NPC is still a story NPC for death (`is_pvp_protected_victim` is False), for
rewards, and when it acts on a player character. When an NPC acts on a PC with a contested social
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

The groups are seeded via `arx seed dev` (cluster `consent`) as a tree. Each row's `default_mode`
is what a player who set no rule on the group or above it gets (#5412):

| Key | Name | Parent | Seeded `default_mode` | Templates and gates |
|-----|------|--------|-----------------------|---------------------|
| `antagonism` | All Antagonism | none (root) | Friends and my whitelist | The umbrella. Framing a character and declaring disfavor read this row itself (#5412). |
| `romantic` | Romantic | none (root) | Everyone | Flirt, Seduce (`refusable_from_npcs=True`, #4418; Seduce joined in #5412) |
| `hostile` | Hostile | `antagonism` | Everyone except my blacklist | Intimidate |
| `taunt` | Taunting | `antagonism` | Everyone except my blacklist | Taunt, in a scene and in a fight against a player character (#5328) |
| `blackmail` | Blackmail | `antagonism` | Everyone except my blacklist | Blackmail |
| `drain` | Feeding & Draining | `antagonism` | Everyone except my blacklist | Feed, Drain |
| `boon` | Boon Asks | `antagonism` | Everyone except my blacklist | Boon, Con a Boon, Charm a Boon, Menace a Boon |
| `manipulative` | Manipulative | `antagonism` | Everyone except my blacklist | Deceive, Persuade |
| `theft` | Theft & Antagonism | `antagonism` | Friends and my whitelist | The physical-theft gate (`steal_permitted`) |
| `receiving-stolen-goods` | Receiving Stolen Goods | `antagonism` | Friends and my whitelist | The hot-item gate |
| `espionage` | Espionage | `antagonism` | Friends and my whitelist | Tasking and its counterplay |
| `embezzlement` | Embezzlement | `antagonism` | Friends and my whitelist | Skimming a house vault |
| `secret-investigation` | Secret Investigation | `antagonism` | Friends and my whitelist | Investigating an officiant's secrets |
| `general` | General | none (root) | Everyone | Perform, Entrance, Calm |
| `makeover` | Makeovers & Styling | none (root) | Ask first | None: the item-use gate, `asks_before_acting=True` (#4187) |

Previously a group under All Antagonism took the root's default, so every antagonism group
read "Friends and my whitelist" and enforcing them would have closed Intimidate, Persuade and
Deceive between strangers. Now each group uses its own default, so the social groups are open
to everyone except the player's blacklist until the player closes them, and one rule on All
Antagonism still covers all eleven groups beneath it. The seed sets a default only when it
creates a row, so production and every populated database keep the rows they have until staff
edit them in the admin (`/admin/arxii/socialconsentcategory/`; the list shows `parent` and
`default_mode`).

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

Two functions decide, one for a tenure and one for a persona. The tenure decision lives in
`world.consent.services.consent_blocks_targeting` (#1909);
`actions.player_interface._tenure_blocks_actor` is a thin delegator kept so the duel challenge
and older callers are untouched. The persona decision,
`world.scenes.action_services.social_action_closed_to_sender` (#5412), is what the three social
action callers ask.

```python
from world.consent.services import consent_blocks_targeting, theft_category

# consent_blocks_targeting(*, owner_tenure, category, actor_tenure) -> bool
#   True if owner_tenure's consent excludes actor_tenure for category. In order:
#   1. master switch off (allow_social_actions=False)  -> blocked
#   2. category=None (uncategorized)                   -> allowed (master switch only)
#   3. a known actor with a blacklist row on the category or any group above it
#      -> blocked, in EVERY mode, ahead of the whitelist and friendship (#5412)
#   4. the mode: the nearest player rule up the chain, else the category's OWN
#      default_mode (#5412), then the mode's own test.
#   Resolution is HIERARCHICAL (#2170): _effective_mode_from_chain walks the ancestor
#   chain [leaf, ..., root]. An absent preference row is NOT auto-allow; it resolves to
#   the category's default too (only allow_social_actions is unique to the pref row).
#   Whitelist and blacklist rows are consulted anywhere on the chain (a parent whitelist
#   admits for children, a parent blacklist bars for them); friendship and rivalry are
#   category-independent. An actor with no tenure (a disguise, a staff puppet) is on no
#   list, so only the mode decides: "Everyone" and "Everyone except my blacklist" admit,
#   the three other modes refuse.

# effective_consent_mode(pref | None, category) -> str
#   The resolved ConsentMode for (player, category): the nearest player rule, else the
#   category's own default_mode. For read surfaces; no caller outside the file.

# theft_category() -> SocialConsentCategory
#   The theft group for the physical-theft gate (flows.inventory.steal). The seed makes
#   `theft` a child of All Antagonism with its own default, Friends and my whitelist. This
#   function only creates a row when none exists (an unseeded database), and that
#   fallback is its own root at ALLOWLIST (opt-in, default-deny).
```

**A group's own default applies (#5412, ADR-5412-B).** Previously
`_effective_mode_from_chain` returned the root's `default_mode` when the player had set no
rule, so a child group's own `default_mode` was an authored field the code ignored (ADR-0113).
Now `chain[0].default_mode`, the group's own, applies when the player set no rule on the group
or on any group above it. A player rule on any ancestor still wins, nearest first, so a
player's All Antagonism rule still covers all eleven groups beneath it. No query is added. The
Privacy page resolves the same way (`resolveEffectiveMode` in
`frontend/src/consent/consentModes.ts`). A player with no saved row sees every category with
these defaults and the same person lists as anybody else (#5839). Opening the page writes
nothing. The first change to the switch or to a category's mode saves the row
(`ensurePreference` in `PrivacyPage.tsx`, one row for changes made together); adding to a list
saves it on the server, and removing from one saves nothing.

**The blacklist refuses in every mode (#5412).** Previously the blacklist was read only under
"Everyone except my blacklist", so `deny/blacklist` under the default "Everyone" wrote a row
that changed nothing. Now `consent_outcome` refuses a known actor with a blacklist row on the
chain before it reads the mode. The same holds for every other caller of the decision (theft,
estates, secrets, tasking). The cost is one more query on a gate the code calls per item.

#### The persona decision and its three callers (#5412, ADR-5412-A)

`social_actions_closed_to_sender(initiator_persona=, target_persona=, action_templates=)`
returns the ids of the given templates that the target's settings close to the sender;
`social_action_closed_to_sender(...)` answers for one template. The facts about the pair (a
block or mute, a hidden identity, the two tenures) are read once, and the consent decision once
per consent group, however many templates share the group. In order:

1. A template that is not a social template is never closed.
2. A target that does not answer for itself (`_target_answers_for_itself` is False: a Story
   NPC that no staff account holds, or a character nobody holds) has no settings and nothing
   is closed. A Story NPC a staff account holds is read like a player character (#5439).
3. A contested social template (`is_contested_social_template`: category social, single
   target) with no consent group is closed, the same case `_refuse_untagged_action_on_pc`
   refuses on a request, so the menu does not offer it. This rule is read before the target's
   tenure, so it also holds for a player character with no current tenure, and the menu, the
   prerequisite and the request path agree.
4. A block or an IC mute between the two closes every social template, whoever sends it
   (`block_services.social_control_excluded_target_ids`), before the Story NPC rule.
5. A Story NPC sender is not refused by consent settings in a group that players cannot refuse
   from NPCs: the player character resists such an action and may not decline it
   (`is_refusable_from_npcs`, ADR-4418). In Romantic, the one group refusable from NPCs, the
   settings apply to the NPC's action.
6. Otherwise `consent_blocks_targeting` decides for the target's tenure, the template's group
   and the sender's tenure, with a hidden identity read as below.

**The decision reads the faces worn, never the persona a client names.** The request endpoint
and the persona menu take the target persona by id, and a client can send the id of any face a
character owns, worn or not. The decision therefore resolves each character to the face it is
wearing (`_worn_faces`, through `active_persona_for_sheet`) and reads the block, the mute and
the hidden identity from those two faces. The answer is the same whichever of a character's
persona ids is named. Previously the decision read the named persona. A whitelisted sender who
named a masked character's primary persona was admitted, which told him who wore the mask, and
a blacklisted sender who named a mask the target was not wearing was read as a stranger. A
character with no face at all (its primary persona is missing) closes every social template.

**The lists are read for the face worn (#5403, ADR-5403-E).** A whitelist row and a friendship
admit the one face they name; another face of the same character is a stranger to them. A
blacklist row refuses the player behind it under any face, and says nothing about the link. So a
masked sender can be on a list under the mask's own name, and a blacklisted sender cannot slip
the list by putting on a mask. Only the TARGET's identity can make the sender a stranger:
`_target_hidden_from` asks the one reveal rule, `identity_revealed_to_viewer`
(`world/scenes/persona_display.py`), about the face the target wears. A primary face is
revealed, a mask (`Persona.is_fake_name`) only to a character who has seen through it, and a
named alter ego never. Against a hidden target the decision is made with no actor, so the lists
and friendship are all ignored: a group open to everyone admits the action and every other mode
refuses it. The master switch still refuses. A block is not a list: an account-level block still
closes the action when the blocker wears a mask, which is the inference the blocker accepted by
blocking the whole account (ADR-0204).

**The refusal sentence.** Whatever closed the action (a group mode, a blacklist row, the master
switch, a block, an IC mute) the sender reads the same sentence, `NOT_RECEPTIVE_REFUSAL`
("{target} is not receptive.", built by `not_receptive_refusal`), naming the persona as the
sender addressed it. It never names the face the target is wearing, which would say who wears
it, and never a real name behind a disguise. A contested template with no group
keeps its own sentence, "That action can't be used on a player character yet." (and the NPC
variant), from `untagged_action_refusal`. The target is told nothing and no row is written,
except the staff flag a blocked pair already wrote (`flag_blocked_contact_attempt`, written
before the refusal is raised).

The three callers:

| Caller | Where | Behaviour |
|--------|-------|-----------|
| The request service | `_refuse_closed_social_targets`, called from `_validate_request_preconditions` right after `_refuse_untagged_action_on_pc`, for the primary and every additional target | Raises `ValidationError(not_receptive_refusal(target))`. The request is refused whole, naming the first closed target; no request, pull or boon row exists. Telnet verbs, `POST /api/action-requests/` and the persona menu's click all arrive here. |
| The action's prerequisite | `SocialConsentPrerequisite` (`actions/prerequisites.py`), returned by `_SocialTemplateAction.get_prerequisites()` | Reads `target_persona_id` from the context and asks the same decision, so `Action.run()` (websocket `execute_action`, REST dispatch) refuses with the same sentence (ADR-4030). It passes when no target is named. |
| The persona menu | `_targeted_scene_actions` in `actions/persona_menu.py` | Drops, without a word, each social template action the decision closes for the clicked persona, and the four Boon asks, which the menu cannot send (it sends no payload; issue #5430 covers their design). It reads the settings once per consent group. No flag or count says an item was dropped, and an item unavailable for another reason (Treat) keeps its reason. |

A sender can infer a setting from an action being absent. The design accepts that: consent is
the one cause that removes an item without a word, because a reason would state the target's
private setting (ADR-5412-A).

**The action panel still lists social actions.** The panel's list
(`GET /api/actions/characters/<id>/available/`, `AvailableActionsView`) is unchanged: it still
carries every social action and shows the target picker for each. A pick the target's settings
close is refused by the request service, and the panel and the two "Attach to Pose" handlers
show the server's sentence as an error toast. The panel does not yet hide an action the target
closes; that belongs to the panel rebuild on #5381.

**The target spec reads no setting.** `_target_spec_for_action` gives a social template a persona
target with fixed filters (same scene, not self). A target's settings are read when the action is
aimed, through the persona decision above, and never when the list is built.

**Framing and disfavor read All Antagonism (#5412).** `accusation_permitted`
(`world/secrets/services.py`: the accuse action, a denouncement, a frame job, a gossip
smear and a planted red herring, #5034) and `_consent_blocks_disfavor` (`world/societies/standing_services.py`) look up the group
by `ANTAGONISM_CATEGORY_KEY` (`world/consent/constants.py`, `"antagonism"`;
`STANDING_DISFAVOR_CONSENT_CATEGORY_KEY` is the same value). Previously they read Hostile,
which resolved to All Antagonism's friends default. Now that Hostile carries its own open
default for Intimidate, they read the All Antagonism row itself, so framing and disfavor stay
friends-only by default. A player's rule, whitelist or blacklist on Hostile moves Intimidate
only; one on All Antagonism moves framing and disfavor and every group beneath it. A missing
row means no gate, as before on a database without the seed. The staff dashboard's
required-content entry `antagonism-social-consent-category` names the row.

**Ask mode.** `ConsentOutcome.ASK` comes back only for a group whose `asks_before_acting` is
set; only REFUSE closes a social action. An ASK outcome keeps the action listed and sends the
request to the target as before.

**Read-side exposure for registry actions (#1181).** Registry actions like `challenge`
carry no `ActionTemplate`, so they never appear in the available-actions list and get no
computed `TargetSpec`. The persona menu leaves the Challenge item out on the server when the
target's master switch or a block closes the challenge (`challenge_is_closed`, #5412), and
dispatch enforces the full gate. `PersonaSerializer` no longer sends a persona-level
`allow_social_actions` field (#1181 added it so the scene UI could hide the affordance): a
sender must not be able to tell the master switch from a block or a group setting, and the
scene payload sends no fact about a target's settings. `allow_social_actions` on
`SocialConsentPreference` and on the Privacy page is the player's own setting and stays.

---

## Requests that are not social actions (#5846)

A block or an IC mute also closes a trade, an offer of treatment, an anima ritual with a
partner, an invitation to a ritual session, a voyage or a mission, and a cast that names
another player's character. None of these reads a consent setting.

Two functions answer for everybody a request names, beside the block reading social actions
use (`world/scenes/block_services.py`):

```python
closed_request_targets(*, sender_sheet, target_sheets, flag=False, scene=None, unless=None) -> list
closed_request_faces(*, sender_sheet, faces, flag=False, scene=None, unless=None) -> list
```

The first reads the faces the characters are **wearing**, for a request to somebody who is
present. The second reads the faces it is given, for a request that is kept under a face
whether that is worn or not: an invitation, a named mentor, an honoree, the face that wrote a
line and the face that holds a rank. Judged by the worn face, a refusal under the named one
would say that the two are one person. The invited player's lists read the same face
(`closed_waiting_ids`). Both return what is closed, in the order given, from one block and mute
read. `flag=True` writes the staff flag for every player asked who has blocked the sender. It
is written for a request that goes through as well, since a block on one face does not close a
request between two others. `unless` exempts a target and is asked only about one that would be
closed or flagged. The caller words the refusal `NOT_RECEPTIVE_REFUSAL` under the name the sender is
shown, before anything is paid, rolled or written.

| Request | Where it is asked |
|---------|-------------------|
| Trade | `require_can_propose` (`world/items/trade/services.py`); the menu's `trade_is_closed` |
| Following someone (#6004) | `following_is_closed` (`world/scenes/follow_services.py`), asked when it starts and at each exit. The persona menu leaves out Follow |
| Treatment, anima ritual | `_refuse_closed_requests` in `create_action_request` (any request with no social template). The persona menu leaves out Treat and the ritual item |
| Ritual session, Soul Tether included | `draft_session` (`world/magic/services/sessions.py`), by the face named. A training site whose trainer it refuses is passed over |
| Cast | `request_technique_cast` (`_refuse_closed_cast_targets`) |
| Voyage, mission invitation | `invite_to_voyage`, `invite_to_mission`, by the face named |
| Makeover ask | `offer_makeover`; list `shown_makeover_requests` |
| Mentoring ask | `create_training_allocation`, `update_training_allocation`, by the face named; list `mentoring_for_account` |
| Sineating plea, stage advance offer | `request_sineating`, and `pending_sineating_from` before a pose that carries a plea is posted; `soul_tether_stage_advance_prompt`, which passes over a closed Sineater and asks another who is there; list `shown_tether_offers` |
| Wedding, seance, conversion consent | `open_ceremony`, by the face named; the three `pending_*_offers_for_account` |
| Scene capture consent | `capture_prescene_interactions`, by the faces that wrote the lines |
| Proposed resonance on a pose | `create_pose_endorsement` and `change_pose_endorsement`, by the face that posed; list `picks_hidden_from_poser`, asked once for a page of poses |
| Held nudge | `hold_behaviour_changes`, which removes the change; list `shown_nudges`. Neither asks about somebody in the same unfinished fight |
| Organization pact proposal | `propose_org_pact`, by the face of everybody leading the other org; list `ListPactsAction` |
| Invitation to join an organization | `invite_to_organization`; lists `/api/societies/offers/` and what telnet `accept org` finds (`OrgInviteHandler`) |
| Organization appeal, application to join one | Never refused, because it is made to the organization. Lists `ListAppealsAction`, `/api/societies/appeals/` and `/api/societies/offers/` (`asks_hidden_from_members`; see [societies.md](societies.md)) |

A character that does not answer for itself (`answers_for_itself`) takes a treatment, a
ritual or a cast as before. A cast between two characters already in one unfinished fight
(`combat.cast_seed.share_a_fight`), a cast that names nobody (an area cast among them) and a
cast on oneself are not asked. A training site asks with the student as the sender, so the
staff flag is written for a student who reaches a trainer who blocked them.

A betrothal waits for no answer, so it asks nobody. A request to borrow an NPC is made between
accounts and names no face, so there is no face to judge.

**Requests already waiting.** `closed_waiting_ids` leaves them out of the target's lists:
`/api/action-requests/` and `/api/action-targets/`, the ritual session list (web and telnet
`ritual sessions`), proposed trades, voyage invitations (`/api/travel/`, telnet `voyage`),
mission invitations (the journal, web and telnet), and the request a bare telnet `accept` or
`deny` picks.
The rows stay, answering one by its number still works, and the sender's lists do not change.
A scene capture request stores no asker, so one already waiting is still listed. A stage
advance offer and a held nudge refuse in silence, because the sender asked for neither by name.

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

The Privacy page shows an asking category's row as **Ask first / Always allow / Never** (the
`ask` / `everyone` / `allowlist` modes under plain names, `frontend/src/consent/consentModes.ts`
`ASKING_MODE_ORDER`) and always shows both person lists. `check_mode_offered`
(`world/consent/services.py`) refuses `ask` on a category that does not ask: for a new rule, an
edited rule and `consent category <group>=ask` (#5709). What happens on ASK is the consumer's
business: for makeovers it is the `MakeoverConsentRequest` ask in `docs/systems/items.md`. See
ADR-4187.

The gate runs when a stylist applies a cosmetic item to another character's real form
(`items.services.usage.makeover_outcome`). A target with no active tenure (an NPC) always
allows.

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
| `add_social_consent_blacklist` (#1698) | `add_social_consent_blacklist()` | Bar a tenure from antagonizing the owner in a category, in every mode (#5412). |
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

The social-action callers read the persona decision from
`world.scenes.action_services` (`social_action_closed_to_sender`,
`social_actions_closed_to_sender`, `not_receptive_refusal`), not from this module.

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
| `GET /api/consent/categories/modes/` | `SocialConsentCategoryViewSet.modes` | IsAuthenticated | Label and guidance per mode, the rows the settings page and `consent modes` show |
| `GET /api/consent/preferences/` | `SocialConsentPreferenceViewSet` | IsTenureOwner | Scoped to requesting player's tenures |
| `GET /api/consent/preferences/for-tenure/<id>/` | `SocialConsentPreferenceViewSet.for_tenure` | IsTenureOwner | Returns preference or synthesized default |
| `POST /api/consent/preferences/` | `SocialConsentPreferenceViewSet` | IsTenureOwner | Create preference for own tenure |
| `PATCH /api/consent/preferences/<id>/` | `SocialConsentPreferenceViewSet` | IsTenureOwner | Update master switch / allow_social_actions |
| `GET /api/consent/category-rules/` | `SocialConsentCategoryRuleViewSet` | IsTenureOwner | Scoped to requesting player's tenures |
| `POST /api/consent/category-rules/` | `SocialConsentCategoryRuleViewSet` | IsTenureOwner | Set per-category mode; a category that has a rule already gets its mode changed (#5839) |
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
   whitelist / Allowlist only); collapses when the global switch is off. A group with no rule
   on its chain reads "Default (mode)", naming the group's own default; a group that takes a
   rule from a group above reads "Inheriting mode from <that group>" (#5412).
3. **Whitelist** — add/remove allowed tenures per category; shown under `ALLOWLIST`,
   `FRIENDS_WHITELIST`, **and** `RIVALS` (friends/mutual-rivals auto-pass, the whitelist is the
   extra-allow list).
4. **Blacklist** (#1698) — `BlacklistManager` (mirrors `WhitelistManager`, keyed on
   `blocked_tenure`); shown under every mode, since a blacklist row refuses in every mode
   (#5412) and a player must be able to see and undo a "deny and blacklist".

Query layer: `consent/api.ts` + `consent/queries.ts` carry the `fetch/add/removeBlacklist`
trio and `useBlacklist` / `useAddBlacklist` / `useRemoveBlacklist` (mirroring the whitelist
hooks). The **deny-and-blacklist** affordance lives on the scene consent prompt
(`scenes/components/ConsentPrompt.tsx` — a "Deny & block" button that sends
`blacklist_actor: true` through `respondToRequest`); the accept-side difficulty-grade picker
(`PLAUSIBILITY_BANDS`) predates #1698.

**A list row names the face that was shown (#5403, ADR-5403-E).** "Deny & block" and the
makeover ask's "Always let" / "Never from" write the row for the face the actor used, a mask
included, and the Privacy page shows that name (`_blacklist_initiator_for_denier`,
`makeover_requests._remember`). A list op names a person by a face the owner was shown
(`persona_id`).

---

The tutorial has a side step, "Terms of Engagement" (offered by the tutor, gated on the first
step), that walks a new player to the consent tree. It is a content-owned mission, so it exists
only where that mission is authored.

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
| `consent blacklist add\|remove\|list …` (#1698) | `add`/`remove_social_consent_blacklist` | People barred in every mode (#5412). |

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
  block also bars the challenge. Since #5412 both causes read the one sentence every closed
  social action reads, `<target> is not receptive.` (`NOT_RECEPTIVE_REFUSAL`), with the name
  the sender is shown for the target, and the persona menu has no Challenge item at all for
  such a target, so neither the sentence nor the menu reveals the block or its direction (the
  anti-derivation invariant) or tells a block from the master switch. A challenge that fails
  for another reason (another room, yourself) keeps its menu row and its own reason. There is
  deliberately no general hostile-cast consent gate.

- **Good-sport kudos curve.** `grant_social_engagement_kudos`
  (`world/progression/services/engagement.py`) converts the week's good-sport acceptances
  (`WeeklySocialEngagement.engagement_events`) into kudos on a diminishing-chance curve: the
  first point of the week is guaranteed, each further point rolls at 80/60/40/20/10%-floor
  indexed by points already banked, capped at 10/week (across all antagonists, not per pair),
  silent.

---

## Integration Points

- **ActionTemplate** (`src/actions/models/action_templates.py`): `consent_category`
  nullable FK. Staff tag social templates; the persona decision reads it (#5412).
- **scenes/action_services.py** (`src/world/scenes/`): `social_action_closed_to_sender` is the
  persona decision the request service, `SocialConsentPrerequisite` and the persona menu ask
  (#5412). `actions/player_interface.py`'s `_tenure_blocks_actor` stays a thin delegator for the
  duel challenge.
- **Roster** (`RosterTenure`): consent ownership; `VisibilityMixin` and all preference
  models use tenure rather than ObjectDB.
- **Codex** (`CodexTeachingOffer`): uses `VisibilityMixin` for offer visibility control.
- **Seed loader** (`arx seed dev`): `"consent"` cluster seeds default categories and tags
  ActionTemplates.

---

## Admin

- `SocialConsentCategoryAdmin` lists and searches categories; the list shows `parent` and
  `default_mode` beside `key` and `name`, and `display_order` is editable inline. Staff set a
  group's default here (#5412).
- `SocialConsentPreferenceAdmin` — per-tenure master switch; inline `SocialConsentCategoryRule`
  editing.
- `SocialConsentWhitelistAdmin` — whitelist entries; `raw_id_fields` for both tenures and
  category.
- `SocialConsentBlacklistAdmin` (#1698) — antagonism-blacklist entries; `raw_id_fields` for
  both tenures and category. Staff triage surface.
- `ConsentGroupAdmin` — group management with inline member editing, shows member count.
  Search by group name or owner's character name.

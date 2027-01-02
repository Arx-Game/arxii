# Character Sheets — Source of Truth

CharacterSheet is the single anchor for all character-related data.

**Source:** `src/world/character_sheets/`

---

## The Model

`CharacterSheet` is OneToOne to ObjectDB (`primary_key=True` — shares pk), holding demographics/appearance fields. Every playable character has one.

The **narrative bio** (concept, real_concept, quote, background, obituary) *and* the **lineage FKs** (family, heritage, tarot_card, tarot_reversed, origin_realm) were sliced out into a separate **`Profile`** model (#1270, slices 1 + 3) so a cover identity can present its own fabricated bio *and* lineage. The sheet owns one `true_profile` (its real bio + lineage), and the PRIMARY persona points at it. `CharacterSheet` keeps read/write forwarding properties (`sheet.concept` → `true_profile.concept`, `sheet.family` → `true_profile.family`, with a `save()` cascade), so existing reads/writes — and all *mechanical* lineage reads — are unchanged; they always resolve to the real `true_profile`. **Cover display is wired** (slices 2 + 3): the profile serializer reads concept/quote/story **and lineage** from the *presented* persona's profile (`_presented_bio_profile`) — the real `true_profile` when revealed, a cover persona's own authored profile when presenting one, else blank/none (never the real bio or lineage for a non-revealed face). The real `fullname` and progression `path` stay reveal-gated (not part of the guise). The cover *authoring* form (letting a player fill in a cover persona's fabricated profile) is the remaining player-facing follow-up. `Profile.beginnings` is a further M2M, to `character_creation.Beginnings` through **`ProfileBeginnings`** (`source`, `note`, `gained_at`, #3775, ADR-0303): every origin the character holds, not just the one from character creation, so a Sleeper's recovered homeland or a reincarnation's remembered life adds a row instead of overwriting the first. `CharacterSheet.beginnings` forwards to `true_profile.beginnings.all()` and is read-only; rows are only ever added through `ProfileBeginnings` so each carries its own `source`.

## Privacy Tiers (#1271)

Each mechanical sheet section carries a player-controlled visibility tier
(`SheetVisibility`: `SELF` / `FRIENDS` / `PUBLIC`) — `stats_visibility`, `skills_visibility`,
`magic_visibility` on `CharacterSheet` (and `standing_visibility`, #3906), defaulting to
`SELF` (the #1109 "private by default" behaviour). Goals, likes and struggles carry no tier:
each entry says who can see it (#5381, which replaced #4106's "never public"). The owner and
staff read every one in `goals` and `quirks`; anyone else reads `known_for`, the active well
known entries and the rumors the character they are on has learned
(`world.secrets.entry_visibility.entries_shown_to_others`, see [quirks.md](quirks.md)), and
never under a mask or a hidden alt. Showing a private entry to a chosen reader is a
per-viewer grant still to be designed (#4113), not a tier. The resolver asks
`CharacterSheet.visibility_field_names()` which tiers exist rather than listing them —
#3923: #3906 added a fifth tier while `_viewer_access_level` kept its own hand-written
four, so on a default sheet it short-circuited to the PUBLIC rank without reading the
allow list and every friend was resolved as a stranger. That omission grants MORE access
and raises nothing, so it went green. A consequence worth knowing: since the default
sheet now HAS a FRIENDS-gated section, a non-privileged viewer always pays one indexed
`PlayerAllowList` `exists()`; the short-circuit only spares privileged viewers now, and
narrowing the tier list to win it back is the bug. **`standing_visibility` (#3906) is
the one that does not default to SELF**:
it defaults to `FRIENDS`, because which houses someone belongs to and what each thinks of
them is the kind of thing a friend would know and a stranger would have to ask about, and
`PUBLIC` is the opt-in for a character who wants their allegiances read off the page. The profile serializer resolves the viewer's openness once
(`_viewer_access_level`: staff/owner = SELF, on the owner's `PlayerAllowList` = FRIENDS, else
PUBLIC) and shows each section when access meets its tier (`SHEET_VISIBILITY_RANK`). The FRIENDS
allow-list lookup runs only when a section is actually FRIENDS-gated, so the all-default case adds
no query.
**A roster page is a persona's page (#5403, ADR-5403-F).** For a viewer who is not the owner or
staff the payload is the page of one persona, resolved by
`world.roster.services.roster_page.roster_page_persona` (today always the primary one; pages for
other personas are expected later). The face, kit disguise or alternate self worn now supplies
nothing, the tiers above apply as usual, and having seen through a mask changes nothing. The
owner and staff read the worn face beside the real character.

What only the body as it is now could say is never on that page, masked or not, because others
see it by looking in the room and a page that carried it would match the figure there to the
page: `worn` is empty; modifiers from equipment, crafted pieces, conditions and markings are left
out of the bonuses, buffed stats and skill values; markings are not listed; a form trait with a
spot on the body is left out, with its striking feature and the height it adds
(`forms.services.appearance.page_reading`, which also reads the true form only, with no kit,
shapeshift or temporary change); a covenant reads as not engaged; and the persona's picture
ignores condition and alternate-self overrides (`lasting_face_url`).

Bio/story tiers (entangled with the presented-identity gating) and the player-facing
tier-setting UI are follow-ups.

## The Reference Sheet (#3898)

The web character sheet (`frontend/src/roster/pages/CharacterSheetPage.tsx`) is the
reference sheet an artist makes for a character, on the Arx Folio system the Gatefold
and character creation already speak. Its styles live in
`frontend/src/character_sheets/sheet.css`, scoped under `.refsheet`; the display
primitives are `character_sheets/components/sheet/`. That file deliberately does not
reuse `character-creation/cg.css`: CG's `.entry` is a *selection* control with a chosen
state and doors, and the sheet only ever describes.

**The plate** is the head: the art, the name with any `PersonaTitle`s composed into the
same `h1`, the concept, the quote, two short glance lines, and the looks strip. The
first glance line is species, Beginning, family and age; the second is one sentence of how
the character looks, without the player's own descriptions, which stay on Physical
(`glanceLines.ts`, #6286). The plate is
painted in night literals in both themes — it is the cover, and a cover does not change
with the reader's lights. Nothing mechanical appears on it: no health, no fatigue, no
attributes.

**Nine sections** replace the old sixteen tabs. Six are public — Sheet, Physical,
Ties, Distinctions, Magic, Gallery (#4151) — then a visible break and three the
character's own player reads: Knowledge (their own secrets, clues, gossip), Estate (purse,
carried, property, the land their organizations hold, agreements, the law) and Growth
(advancement, sheet-change requests, languages, origin story). Estate is named for what
it holds rather than "Holdings", which reads as fiefs in this genre and is not what the
section is; it is also the word the will copy inside it already uses (#3901). Friends left the sheet for `/profile/friends`: an OOC
trusted-partner list belongs to the account, not to a character.

**The private sheet (#4124).** The payload's `beats` (`BeatEntry`: the beat, its stage,
the answers the character holds from it, the line, `unknown`) is built only for the
owner and staff (`_build_beats`, the goals gate). When it arrives, the Sheet tab draws
one "Public sheet" heading over the page and one "Private sheet" region (`BeatsBand`)
set apart by a tone shift (`.refsheet-private`) and nothing else: no per-section
caption says who may read it (ApostateCD, 2026-10-03). The origin rows are read through
`CharacterSheet.origin_slot_rows`, a cached handler a `CharacterOriginSlot` save clears
(ADR-0278); the Story tab's `origin_slots` are the prompt rows alone.

**Gating is render-or-vanish.** A block a viewer may not read is absent, and the page
keeps its shape for a stranger, a friend and the owner alike — no empty-state cards. The
abilities band is gated by the
`stats_visibility` / `skills_visibility` tiers, which the serializer already enforces by
emptying those sections; the frontend renders what it is handed and never re-implements a
tier.

**Likes, struggles and goals (#5381)** follow the same rule, by entry and not by tier. The
payload's `goals` and `quirks` are the owner's and staff's full lists and `known_for` is
what anyone else may read. Another player's page draws `known_for` as one "Known for" list
on the public sheet, under the three columns, with no control. The owner's and staff's
entries are on the private sheet, above the beats: the character's own player has three
working sections there (each entry's visibility, its record of uses with a note under
each, its journal, and the changes the server allows), and staff and the waiting sheet
read the same sections with no control. The components are
`frontend/src/quirks/components/sheet/` (`OwnEntries`, `EntryDetail`, `KnownFor` with
`ReadOnlyEntries`); `SheetPanel` only chooses which to mount, by whether the viewer plays
the character and what the payload carried. The page decides nothing about who may read an
entry. The guidelines band (`GuidelinesBand`, titled "Guidelines") no longer lists goals:
it holds the enemy's public line and the Introductions, and shows when either is there.
Detail: `docs/systems/quirks.md`, "The sheet". A viewer who gets neither band is offered a rumor about the character in their
place. Condition on Physical reads as sentences for the owner and staff, and as one
observational line for everyone else.

**`looks`, `profile_picture`, `viewer_is_friend` and `plate_ink`** are the payload's
contribution. A **look** is a picture with a saved 4:5 crop (#4151). `_build_looks`
returns every look the character may show (the current tenure's and the character's
art, through `gallery_for`; hidden art and NSFW pictures never), each at its cropped URL
(`look_url`) with the `MoodOption` it shows, the worn one first, in two queries;
`profile_picture` is the worn look's crop via the query-free `portrait_url`. A page that does not reveal the identity (a page for a persona other than the primary one; none exists today) sends that persona's own picture or the placeholder, no `looks`, and no `viewer_is_friend` or `current_residence` (#4889). The primary persona's page sends the real ones whatever is worn (ADR-5403-F). The strip
labels each look by its mood and numbers a repeat ("Furious 2"); the owner clicking one
calls `POST /api/roster/entries/{pk}/set_profile_picture/`, and the owner's **Add** tile
opens the Add a look flow (pick or upload a picture, crop it). There is no instruction
line on the plate. `viewer_is_friend` (owner, staff, or the owner's allow list, and only where the real face shows) decides
whether the Gallery veils NSFW pictures. `plate_ink` (`PlateInk`: ember / verdigris / rose / night) is OOC chrome, ungated,
and picked in settings rather than on the sheet. `theming.aura`, the raw aura shares, goes to
the owner and staff only (null for anyone else): another character's aura is read only with a
sight (#5403).

**The Gallery (#4151)** is a public section laid out after its approved demo: looks as a
4:5 grid on the left, every other picture one at a time in a tall frame with thumbnails
on the right, full size on click (`character_sheets/components/sheet/gallery/`). Words
appear on hover only when written, tools on hover only for the character's player or
staff; a stranger sees NSFW pictures veiled until clicked, a friend sees them plain, and
a signed-out visitor sees no art anywhere (the sheet already needs an account). The
cropper locks the frame to 4:5 (`cropMath.ts`: corners resize from the opposite corner,
edges from the opposite edge staying centred). It reads and writes
`/api/roster/tenure-media/` (see `roster.md`), which replaced the Profile Media page and
named galleries.

**`worn` and `mentors`** are the payload's other two contributions. `_build_worn` lists
what the character has on, for the owner and staff only (#5403): everyone else sees clothing
by looking in the room. `compute_worn_visibility`, the same predicate the look command and
the show/conceal verbs use, sets `is_hidden` on a covered piece so the sheet can say it is
there and unseen. This lives on the sheet rather than on `EquippedItemViewSet` because that
endpoint answers only for a character its caller plays. `_build_mentors` returns the active
`MentorBond` rows (#1165) in both directions, each saying what the OTHER party is; it is
owner and staff only, matching the covenant roles it sits beside, because a Mentor's Vow
is sworn inside a covenant.

**`natural_weapons`** (#4898) is the owner's and staff's: claws, a bite or horns a gift
gave the character (`ItemInstance.natural_weapon_gift`, see docs/systems/items.md "Natural
weapons"); every other viewer gets an empty list. `_build_natural_weapons` returns one
`NaturalWeaponEntry` per weapon: `id`, `name`, `gift_name`, `from_species` (the
`CharacterGift.origin` is a species grant), `damage` (the item's `effective_weapon_damage`,
quality applied), `damage_type` (its name, blank for none), `facets` (attached facet names),
`facets_used` (the crafted ones, which `facet_capacity` limits) and `facet_capacity`. One
query when the character has none, three when it has some, however many. For the owner and
staff `_build_worn` leaves a natural weapon out of Wearing, since its own block shows it;
anyone else still sees it there as a thing worn on the skin. Physical draws it as the
Natural weapons block (`NaturalWeapons.tsx`): the name, an Unarmed tag, "From the species
gift X." or "From the gift X.", and one line of damage, facets ("Keenness, 1 of 1") and
"cannot be taken away".

**`combat_style`** (#4921, slice 5 of #4844) is the owner's and staff's too: the
`CharacterSheet.combat_style` chosen in character creation, or null (for anyone else, and
for a character with no style). `_build_combat_style` returns a `CombatStyleSection`: `id`,
`name`, `description`, `defense_style`, `defense_style_display`, `armor_share_tenths`,
`hit_stat_name`, `weapon_kinds` and `armor_kinds` (`GearKindLabel` rows from
`world.covenants.style_profile`, the same fields the list of styles has), `skill_name` (the
style's own skill, blank with none), `skill_value` (the character's value in it, 0
untrained), `tradition_name` (the character's active Tradition when it teaches the style,
else the first Tradition that does in `sort_order`, null when none does) and `vows` (the
id and name of each of the style's `compatible_roles`, in name order). The style rides the sheet
query (`_COMBAT_STYLE_SELECT_RELATED`), so a sheet with no style pays nothing; one with a
style pays four plain queries, fixed however many kinds, Traditions or vows it has (its
gear kinds, its skill value, the Tradition to name, its vows). The front of the sheet draws
it beside the Gift as the Fighting style block (`FightingStyle.tsx`): the name, the defense
style as a tag, the description, then Tradition, Attacks, Defends and Vows rows (`styleLines.ts` writes the middle two; an empty row is dropped) and the skill with
its value. The character's own player chooses or changes the style there (#6214), from
`GET /api/covenants/combat-styles/` and through `choose_fighting_style`. The style skill also shows among the trained
skills.

Threads under Magic reuse the existing thread list endpoint, narrowed to one character by
`ThreadFilter.owner` (#3898) — the list is account-scoped, so without it an account with
alts read every character's threads on whichever sheet it opened.

**The composed panels were re-skinned, not merely reparented.** `RelationshipsSection`,
`KinshipPanel`, `ReputationTab`, `TitlesPanel`, `DistinctionsTab` and `SpellbookTab` now
draw in the sheet's own primitives, and each lost something that only made sense when it
was a tab of its own: the duplicate "Relationships" header a panel drew inside the
heading the sheet already draws, the soul-tether card whose entire body was the words
"No active soul tethers.", and the spellbook's four workbench links, which under the
section row read as a second navigation bar. A panel composed into a section draws no
heading at that weight — `Subheading` is the one it uses for a group inside a section.

**Estate's Domains block** (#3901) names the land the character's organizations hold:
the domain, whose it is, and the area it decorates. The gate is ACTIVE membership and
nothing more — `_build_domains` reads the character's personas' memberships where
`left_at` and `exiled_at` are both null. That a house holds a stretch of land is not a
secret anyone keeps; whether this character may walk into it is a different question,
answered by `LocationTenancy` against the land rather than by anything on the sheet.

The block exists because deleting it would have been worse. A `Domain` is org-owned
(`owner_org`, the #1884/#930 ruling) and a `Building` is individual-owned
(`owner_persona` is its only ownership field), so org land on a personal page muddies
what the section is — but a player coming onto a roster character may have no idea their
house holds a keep, and nothing else on the sheet could tell them. Render-or-vanish
matters more here than anywhere: most organizations hold no land at all, so the block is
absent far more often than it is present.

**Estate has no "Owed and Owing" block**, which the spec asks for. Half of it has
nothing to read: `currency.DebtInstrument` and both obligation models are
organization-to-organization, and no character-level debt exists anywhere in `world`. The
other half, contracts, DOES have a model — `currency.Contract` is persona to persona,
with collateral, garnishment and formality — and it has no frontend surface anywhere in
the app; Agreements covers wills, claims and settlements, not contracts. So the block is
absent because building it means building a contracts surface from nothing, which is its
own issue. It is not absent because the data was already shown elsewhere.

**Ties visibility was settled by #3906.** Covenant is PUBLIC — a covenant role is a thing
a character IS in the world, the way a title is, and the Titles block beside it has always
been public. Standing is FRIENDS by default with `standing_visibility` as the opt-in to
`PUBLIC`. Public about a *face*, though, not about the body behind it (#4207, #4208):
`CharacterCovenantRole` is keyed on the sheet for its mechanics, and every row also records
the persona the vow was sworn under (`sworn_as`, PRIMARY or ESTABLISHED, never a mask). The
block shows the rows sworn under the face the sheet is presenting, so an alt's sheet shows
the alt's covenant and not the primary's, a mask shows none, and nobody learns who is behind
a face here. Rows sworn under the character's *other* faces reach only a viewer who may
read the link between the faces: the owner and staff (`privileged`), or on an alt anyone it
is revealed to (`reveal_identity`; they discovered the primary behind it). On the primary
face `reveal_identity` is true for everyone, since the face is the identity, so it says
nothing about the alts and they stay hidden there. Each entry carries `sworn_as`, blank
when it is the presented face, else the face's name ("as Robert"). The Titles block needs
no such gate because `achievements.PersonaTitle` hangs on the persona (ADR-0253).

Both blocks now read the **sheet payload** (`standing`, `covenants`) rather than calling
the society and covenant-role endpoints. That is not a refactor for tidiness: all three of
those endpoints answer only for the characters the REQUESTER plays, so as a visitor they
returned nothing whatever the visibility field said, and as the owner they returned every
character on the account and had to be filtered client-side to the viewed persona.
`_build_standing` queries `OrganizationMembership` / `OrganizationReputation` directly off
the presented persona and `_build_covenants` reads `covenant_role_assignments` off the
sheet; `_section_visible(access, sheet.standing_visibility)` empties `standing` for a
viewer below the tier, so what the client renders is already the answer.

Both blocks then **vanish when empty**, and here render-or-vanish is a correctness rule
rather than a style one: a withheld section and an unaffiliated character arrive at the
client identically, so a line reading "They belong to nobody" would be a flat lie on
every stranger's view of a character who belongs to three houses. Vanishing also leaks
nothing — a hidden rail and an empty one look the same, which is what a privacy tier is
supposed to buy. Titles beside it keeps its empty-state line and is right to: it is
never withheld, so its empty state is always true. Note the prefetch
shape: `standing` deliberately does NOT ride a `personas__organization_memberships`
prefetch — a top-level prefetch through `personas` cannot reuse the `cached_personas`
Prefetch and re-fetches every persona to redescend, which cost four extra queries for
three rows of output.

**Three gaps were open questions rather than unfinished work, and each now has its own
issue.** A stranger's rumor band renders but is passed nothing, because which guideline a
rumor may draw from, and in whose words, needs a mechanically determined rumor system
first (**#3903**). The plate's portrait needs rights on public-facing art and flags so
viewers can filter by preference, with friends seeing whatever image someone is showing
(**#3904**); a look still does NOT follow the character's declared mood, since
a mood is inward and owner-only (#2994) and driving a public
portrait from it would publish exactly what that ruling keeps private. And the Gift
sentence names no tradition, because `GiftEntry` carries no tradition field and tradition
membership lives on the character rather than the gift — provenance at acquisition is
**#3905**.

**The aura is a proportional strip**, three segments sized by their shares with the split
said in words beneath ("A fifth celestial, a third primal, the rest abyssal."). The strip
carries the proportions so the figures themselves never reach the page, which is how it
satisfies both the spec and the magic app's standing rule that player-facing data is
narrative rather than numerical. `.refsheet-aura` and its three segment rules had been
written and left unconnected; #3898's second review caught that, the same shape as
`plate_ink`.

**Two blocks appear that the demo does not draw**, both carried forward from the old
sixteen-tab page rather than added here, and both now in the sheet's own vocabulary
rather than the old page's utility classes. Worship (the public faith line, the owner's
Pray door, visions, and staff-only prayers) sits at the foot of the Sheet section; and
At a glance carries a Tarot row. Removing a live feature to match a drawing is not this
branch's call, so they are re-skinned and recorded.

Two things deliberately keep their old chrome. `OwnedDwellingsCard` and
`TenantedRoomsCard` under Estate are shared with the Renown page, so re-skinning them
would change a surface outside this issue; and the cards under Estate and Growth are
forms rather than reference reading. Both are recorded in the roadmap as remaining.

## Staff Edit Mode (#3988)

Staff build or repair any sheet on the sheet page itself. The header's **Edit** toggle
(`StaffEditToggle`, drawn when the payload carries `staff_edit`, which it does for staff
only; on for the tab, in sessionStorage) turns the plate's name, concept and quote, the
glance's identity choices (Kind, From, House, Tarot, Gender) and the description and
background into in-place fields (`StaffEditable`), and adds a **Staff edit** band for the
fields the sheet never draws or draws only when filled (real concept, the Actor's Sheet
answers, obituary, heritage, build, pronouns, tarot reversed, birth year, exact height and
weight, vocation, social rank). Marital status is not here: it is derived from the kinship
graph's unions (#4232), and staff record a marriage on the Kinsperson admin page's Spouses
section. An empty field keeps a slot. A save calls
`PATCH /api/character-sheets/{id}/staff-edit/` and the answer replaces the sheet cache. The
character-creation waiting sheet mounts the same mode for staff reviewing an application, limited
to the fields a draft holds and saving to the draft (#6198, `docs/systems/character_creation.md`,
"The waiting sheet").

- **Every prose field is versioned.** `ProfileTextField` covers background, concept, real concept, quote, obituary, the physical
  description and the Glimpse (#4224, stored on the aura). The description lives on `CharacterSheet.additional_desc` but its versions
  hang off the true profile, so one timeline covers the character; `set_physical_description`
  writes through `update_profile_text`. Blanking a field saves an empty version.
- **Who may act for a character** is one rule, `plays_character_now(user, roster_entry)`: the
  account of the current tenure (#5766). `can_edit_character_sheet` adds staff and gates the
  payload's `can_edit`, the stat and maturation points, the XP ledger and the origin-story
  edits; the standoff profile takes the rule without staff. A character nobody plays belongs
  to staff. `RosterEntry.first_tenure` and `player_number == 1` say who played first, which
  is credit and never permission.
- **Restore** writes a past version back as a new one; nothing is deleted
  (`POST /api/character-sheets/{id}/profile-text-versions/{version_id}/restore/`).
- **The timeline** is `GET /api/character-sheets/{id}/profile-text-versions/`. Each entry carries
  its IC date and Era, and a request-driven one carries the player's reasoning. Anyone but the
  owner and staff gets an empty list.
- **History is tenure-scoped for players** (ADR-3988, amending #2631): staff see every
  version; the current player sees those written since their own current tenure began, so
  a new roster tenant never reads the previous player's prose (the first player sees all of
  it). A captured original is dated to the character's creation. The real concept's history
  is staff-only. An admin edit of the description is versioned too.
- **Rename** (`rename_character`) moves the key, the primary persona's name and the
  particled-name aliases together.
- A sheet with no `true_profile` gets one on its first edit (`ensure_true_profile`).
- Table update requests still offer only the four player-requestable fields
  (`PLAYER_REQUESTABLE_TEXT_FIELDS`).

**Piece B, the CG rows (#4221).** In edit mode a rows band edits every family CG writes,
each through a staff action on the sheet API (`staff_views.StaffSheetRowsMixin`, inputs in
`staff_serializers.py`): `staff-stats` (stored values, 10 to 50 in steps of 10, #5091; `TraitChangeSource.STAFF_EDIT`; fills
vitals if missing), `staff-skills`, `staff-distinctions` / `staff-distinction` (add, re-rank,
remove), `staff-form`, `staff-beginnings`, `staff-path` (the first path only, plus the class
level), `staff-goals` (revision limit bypassed), `staff-worship`, `staff-markings` /
`staff-marking-remove`, `staff-enemy`, `staff-introductions`, `staff-vitals`, and
`staff-options` (the pickers, the species' form palette included). A choice runs what CG runs
for it: a gender edit sets the pronoun forms, a species its gifts, languages and codex, a
beginning its rituals, codex and languages, a path its codex and Chosen patronage. The staff
payload block carries the stored rows by id (`StaffEditRows`).

**Piece C, magic (#4224).** A giftless sheet gets a Grant magic stepper in the rows band:
`staff-magic-options?tradition=&gift=` narrows tradition, gift (offered on the sheet's path),
techniques (pool, tradition signatures and species gifts, finished only, up to the sheet's
pick limit) and resonance; `POST staff-magic` validates with
`validate_staff_magic` and writes through `provision_magic`, the same writer CG's finalize
uses. The stage's rules hold and its costs do not; a sheet that already holds a gift is
refused (changing magic is not edit mode). Since #5394 the stepper asks for no stat, skill or
ritual name and the options payload lists no `stats` or `skills`: the character's magic check
rolls her Path's stats and skill, and Grant magic makes no anima ritual (ADR-5394). Grant
magic writes no skills, so the Path skill's start at 10 applies to creation only. The Glimpse is a versioned
prose field (`ProfileTextField.GLIMPSE`, routed to `CharacterAura.glimpse_story`) edited in
the Spellbook's aura rail; a sheet with no aura refuses it. `StaffEditRows` adds `has_gift`
and `has_aura`.

**Piece D, kinship, estate and reputation (#4226).** The rows band adds a family tree
editor (claim an open position or place the character in a family), a residence editor
(rooms are searched with `staff-estate-options?room=`, never listed), property, house
claim, vacancy and reputation. The actions are `staff-kinship`, `staff-residence`,
`staff-property` (blank uses the Beginnings' grant profile), `staff-house-claim`,
`staff-vacancy` and `staff-reputation` (sets the value, the clamp holds); each writes
through `world.character_creation.estate_writer`. `StaffEditRows` adds `kin_node`,
`residences`, `properties` and `reputations`.

**Piece E, group fit (#4229).** Placing a character into a group that already shares
play state: the rows band adds Identities, Titles, Ties, Covenants and Mentor bonds, each
writing through `world.character_sheets.group_writer` and the owning app's own service,
skipping what a player pays or proves (XP, the established-persona cap, induction, the
level band) and announcing nothing to another character. Other characters are searched
(`staff-group-options?character=`), never listed.

- Identities: `staff-personas` (an ESTABLISHED persona past the cap), `staff-persona`
  (rename and/or cover bio; the bio goes through `set_persona_profile`, which now writes
  every changed field through `update_profile_text`, so a guise keeps version history),
  `staff-persona-remove` (refused when anything protected stands behind the persona, such as
  its poses; a worn face returns the character to their own first).
- Titles: `staff-titles` (a TITLE reward or one of that face's own deeds, written as a
  `PersonaTitle` directly so an achievement's bonus modifiers are never reapplied),
  `staff-title-remove`, `staff-noble-title` (`pass_title` to the character's kinsperson).
- Ties (#3957): `staff-tie-labels` declares a label on either side of a tie with a searched
  character; `staff-tie-label` shifts, reveals or ends one; `staff-tie` sets a side's summary
  and claimed tier (`staff_set_tier`, no XP and no capstone). A played character's label is
  declared under their open tenure and counts at once; a character nobody plays gets a
  waiting label (`RelationshipLabel.staff_seeded`, no tenure) that binds to the tenure that
  picks the character up (ADR-4229).
- Covenants: `staff-covenant-roles` (`assign_covenant_role`, sworn under the character's own
  face, no induction session, band gate or sworn act) and `staff-covenant-role` (one change
  per call: role, rank through `set_member_rank`, engage or disengage, end). Engaging keeps
  its gift, technique and capability grants and tells the character what they gained.
- Mentor bonds: `staff-mentor-bonds` (`establish_mentor_bond(staff_override=True)`: a pair
  outside the band is bonded, and its row carries `mentor_band_problem` as a warning; the
  sidekick cap holds) and `staff-mentor-bond-end`.
- Looks need nothing new: the gallery (#4151) already lets staff upload character art onto
  the entry, tag moods, crop looks and wear one as the profile picture.

`StaffEditRows` adds `personas`, `titles`, `noble_titles`, `ties`, `covenant_roles` and
`mentor_bonds`. `test_staff_completeness` builds every family `finalize_character` writes
(less the onboarding missions and point conversion) on a bare `mint_gm_character` sheet
through the staff endpoints alone.

**GMs edit the NPCs they own (#4418, ADR-4418).** `can_edit_npc_sheet(user, sheet)` is staff,
or the account that is `RosterEntry.created_by_account` of a story NPC (`is_story_npc`). It
gates exactly seven actions: `staff-edit`, `staff-stats`, `staff-skills`, `staff-path`,
`staff-magic`, `staff-magic-options` and `staff-options` (identity, prose, stats, skills,
path and magic), and the sheet payload's `staff_edit` block follows it. Anyone else gets a 404.
`can_staff_edit_sheet` stays staff-only, so houses, titles, kinship, group fit and the rest
of the rows band are still staff's. A borrower during a loan is not the owner and edits
nothing.

## Web Sheet Mechanics Display (#3042)

The `stats`/`skills` sections of `CharacterSheetSerializer` were always built (`_build_stats`/
`_build_skills`) and gated by the tiers above, but had no frontend consumer — a player's own
12 stats and skill ratings were invisible on the web sheet. `_build_stats` returns
the stored values (ADR-5091, #5091: a stat of 20 reads 20, no divisor at the edge), as
`_build_skills` does for skills, so stats, skills and threads all read on one scale. `frontend/src/character_sheets/components/
MechanicsSection.tsx` renders both on the character sheet's Sheet tab
(`roster/pages/CharacterSheetPage.tsx`), reading `useCharacterSheetQuery` and rendering whatever
`stats`/`skills` the API returns — it does not re-implement visibility client-side.
**Buffed stats (#4730):** `buffed_stats` (`_build_buffed_stats`, same visibility as `stats`) maps a
stat name to the display value the game uses (stored plus `get_trait_modifier`, ÷10) for a stat a
buff changes, and leaves the rest out. `AbilitiesBand` shows "2 (9 with buffs)" (or "with debuffs" when it is lower) for those and one
number for the rest. It prices through `trait_modifiers_for_sheet`, one pass over the stat list, so
the queries follow the stats buffed and not the conditions carrying the buffs (journey in
`test_stat_buffs_valued_and_tapered_journeys.py`). The magic
section's `resonances` (claimed-resonance balances, already serialized by `_build_magic_resonances`,
#2032) similarly had no frontend consumer; `SpellbookTab.tsx` now renders a "Resonances" card
alongside Gifts/Motif/Aura. Per-trait development-point progress is NOT part of this payload
(deferred to #3039's landing) — the skill entry's `at_boundary` flag is the only progress signal (its `value` is the stored rating plus `modifier`, the number a roll uses, #4820)
shown today.

**What the magic check rolls (#5394).** The magic section carries `magic_check`
(`MagicCheckSection` in `types.py`): `stats`, a list of `{id, name}` for the stats of the
character's current Path in name order, and `skill`, `{id, name}` for the active skill of the
Path's casting style, or null. `magic_check_section(path)` builds it and `_build_magic_check`
reads the Path from the prefetched path history (`_SHARED_PATH_HISTORY_PREFETCH` joins
`path__style__skill`). It is null for a character with no Path, lists no stat while staff have
not set the Path's, and never opens the magic section by itself, because a character with no
magic holds a Path too. `SpellbookTab.tsx` shows it as one "Magic check" line, "Stamina +
Manifestation". A technique that names its own skill, or a Gift with its own style, rolls that
skill in its place, so the line states the Path's rule and not every technique's roll.
`anima_ritual` in the same section is null until the character creates her ritual, which
she does after creation from this tab's "Create anima ritual" button (#5210); the waiting sheet builds the same `magic_check` from the
draft's Path.

## The Bonuses band (#5206)

The payload's `bonuses` section lists every bonus total the character has and what gave
each one. `_build_bonuses(sheet)` turns `world.mechanics.bonuses.bonus_groups_for_sheet(sheet)`
into `BonusGroupEntry` rows (`types.py`): one group per modifier category, with `category`
and `heading` (the category's name printed the way a card prints a term, first letter
capitalized: "Aspect", "Roll modifier", "Stat"); each group holds `BonusRowEntry` rows with
`target`, `label`, `definition` (the same hover text the card's term shows), `total`,
`immune`, and `sources`, a list of `BonusSourceEntry` (`label`, `value`). The band counts
what a roll counts: cards, a home's comfort, achievement rewards and worn equipment. A
feature's bonus drops out while clothing covers it, and targets marked
`ModifierTarget.spent_at_creation` are left out. The valuation is described in
`docs/systems/mechanics.md` under "The Bonuses band".

**Visibility follows statistics.** `bonuses` is built only when the stats section shows
(`show_stats`), so a stranger never receives it while `stats_visibility` keeps statistics
private. The owner always receives it, because statistics are always visible to their owner.
Otherwise the section is an empty list.

**The band on the page.** `frontend/src/character_sheets/components/sheet/BonusesBand.tsx`
draws it on the Sheet tab, under Abilities (`SheetPanel`). The character-creation waiting
sheet (`docs/systems/character_creation.md`, "The waiting sheet") fills the same section from
a draft's cards and home comfort, so the same band draws it before approval.

## A player's own secrets (#5206)

Owner ruling (2026-11-26): a sheet shows its own player everything but GM and staff notes,
so a player always sees the secrets about their character that the character knows, though
no other player sees them unless they are shared. The payload's `secrets` is that list for
the owner and staff (`[]` for anyone else): `world.secrets.own.own_secret_entries(sheet)`,
one read of the secret shelf `secrets_owned_by(sheet)` (the subject-aware secrets, and any a
held record has since granted; a secret the character does not know about itself stays
off), most dangerous first, then newest. Each row is an `OwnSecretEntry` (`types.py`),
shaped like a known-secrets row and read in full by its subject; `own_secret_entry` builds
it, and the character-creation waiting sheet builds its own list through the same function,
so the two read the same. The Knowledge tab's Secrets column (`KnowledgePanel`, given
`ownSecrets`) draws it through `SecretsTab`'s `secrets` prop.

## The family name is said once (#5206)

`compose_fullname(key, family_name)` in `serializers.py` composes the real full name for the
identity section. Character creation already keys a character "First Family", so the family's
name is added only to a key that does not already end with it: a character made in creation
reads "Wren Marrow", not "Wren Marrow Marrow", and a staff-made "Alaric" in house Valardin
still reads "Alaric Valardin". The waiting sheet composes its name with the same function.

## A newly approved owner reads their own sheet (#5206)

`RosterTenure.related_cache_fields` now includes `roster_entry`, so saving a tenure clears its
roster entry's cached properties, `cached_tenures` among them. Approval read the new roster
entry's tenures before it wrote the player's tenure, and the identity-mapped entry kept that
empty list, so in the process that approved the character the new owner was served a
stranger's sheet until a restart. `world/character_creation/tests/test_approved_owner_sheet.py`
guards it.

## Related Models

All character-related models FK back to CharacterSheet:

- **`Profile`** (#1270) — the narrative bio surface a persona presents. `CharacterSheet.true_profile` (OneToOne) is the real bio; `Persona.profile` (FK) is the bio that face presents (PRIMARY → the sheet's `true_profile`; a cover persona may own its own). Null `Persona.profile` falls back to the sheet's `true_profile`.
- **`Persona`** (scenes) — IC identity of a character. FK via `character_sheet`. A character can have multiple personas (PRIMARY, ESTABLISHED, TEMPORARY). The unique PRIMARY persona per sheet is accessed via `sheet.primary_persona`.
- **`RosterEntry`** (roster) — tracks which character is being played and by whom. OneToOne to CharacterSheet.
- **`CharacterVitals`** (vitals) — health/status tracking. OneToOne to CharacterSheet.
- Mechanical systems (combat, magic, achievements, etc.) — FK to CharacterSheet.

## Primary Persona Invariant

Every CharacterSheet should have exactly one Persona with `persona_type=PRIMARY`. This is enforced by a partial unique constraint. The `primary_persona` cached property on CharacterSheet fetches it. If no PRIMARY exists, it raises `Persona.DoesNotExist` — intentionally loud, not a silent None.

## Character Creation

Use `world.character_sheets.services.create_character_with_sheet()` to create a playable character. It atomically creates the Character typeclass, CharacterSheet, and PRIMARY Persona in a single transaction. This is the blessed creation path — factories and the character_creation app both use it.

## Display Helpers

Three display tiers for character identity, primary implementations on Persona:

- **`display_ic()`** — Just the persona name. What IC observers see.
- **`display_with_history()`** — Adds tenure disambiguation (e.g., "Bob (Thomas #2)") when there's ambiguity; collapses redundancy when persona name matches character name.
- **`display_to_staff()`** — Full staff context including account: "Bob (Thomas #2, played by Fred)".

CharacterSheet has thin delegates that call `primary_persona.display_*()`:

```python
sheet.display_to_staff()                # uses primary persona
persona.display_to_staff()              # uses that specific persona
membership.persona.display_to_staff()   # context-pinned persona (e.g., GM table)
```

When a caller has a specific persona (membership, event enrollment, etc.), call display helpers directly on the persona. When you have only a sheet, use the delegates.

## Why Not CharacterIdentity?

`CharacterIdentity` existed historically as a separate model and was deleted in the 2026-04 refactor. Its only unique contribution was `active_persona` — which is now derived from `persona_type=PRIMARY`. Having two OneToOne peers (CharacterSheet + CharacterIdentity) hanging off the same ObjectDB was confusing to agents reading the code.

---

## Mood (#2994)

A character's mood is every feeling she carries, deepest first. Nothing stores it (#5614, owner
ruling 2026-12-21; `CharacterSheet.current_mood` was removed in migration 0217): `mood_words(sheet)`
in `world/magic/services/moods.py` works it out from her cached feelings, and it belongs to the
character, not a `Persona`, because a mask doesn't change how the person underneath feels.
**INTERNAL and SILENT by design**: `feel <mood>` (`SetMoodAction`, `actions/definitions/mood.py`)
never calls `message_location` or `record_interaction` — no room echo, no scene Interaction row, no
look/appearance rendering. `feel` alone lists her feelings (`ListFeelingsAction`) and `feel clear`
drops the free ones (`ClearMoodAction`). A feeling needs a running scene and ends with it. A word
alone is a free feeling with no mechanical effect; a word declared with a reason (`feel <mood>
because <reason>`, or a pose's Feeling row) lays the hidden condition its `MoodOption.condition`
names, which kindles the resonance that feeling belongs to and costs fatigue of
`MoodOption.fatigue_category` for each level. The whole rule is in `magic.md`, "A declared mood
kindles".

Detection is earned, not ambient: a study for mood (`study <name> for mood`, `sense <name>`, the
Study menu's Mood; `StudyAction` with `purpose="mood"`, #5423) and a look with aura sight up (#5617)
are the only ways another character learns a mood. The study needs a `skills.Specialization` named "Empathy" (value at least 1; "You lack
the empathy to read others." otherwise) and reads the look's one roll per scene, raised by the
Empathy value. A success privately tells the studier "You sense that {name} feels {mood}.", with
every word she feels joined into one list and then a line for each feeling with depth ("Seething:
depth 3/3."), or "You sense nothing special." when she feels nothing; the target is never notified
(SILENT). Both ways show the same lines (`sensed_feeling_lines`), and neither shows a reason (#5617).

The mood is exposed on `CharacterSheetSerializer` as `identity.mood`, a list of words — owner/staff
only, an empty list for every other viewer (mirrors the age-axes leak-table pattern). `MoodOption` is a
curated, content-authored lookup (`character_sheets.moodoption` in `core_management
.content_export.CONTENT_MODELS`) — it ships EMPTY in code; states (angry, upset, happy, sad, calm,
flirty, PLACEHOLDER-extendable) arrive via the lore repo's content round trip.

## Enums (types.py)

```python
# Marital status is no longer a sheet enum (#4232): ``world.roster.constants.MaritalStatus``
# is derived by ``world.roster.services.kinship.marital_status_of`` from the unions.

from world.character_sheets.types import Gender as GenderChoices
# Values: MALE, FEMALE, NON_BINARY, OTHER
# Note: This TextChoices enum is separate from the Gender model below.
```

---

## Lookup Tables (SharedMemoryModel - cached, rarely change)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `CharacterEnemy` | Who wants the character to fail, priced (#3621, ADR-0279) | `character`, `kind` (`EnemyKind`), `organization` / `family` / `figure_name`, `power_tier` (`EnemyPowerTier`), `reach` (`societies.EnemyReach`), `degree` (`EnemyDegree`), `price`, `why`, `public_line`, `secret`, `reason` (FK `EnemyReason`, #3709) (nullable), `status` (`EnemyStatus`: placed / pending). Written at CG finalize; `CharacterEnemyAdmin` recomputes the price when staff place a free-written one |
| `Heritage` | Origin story types (Sleeper, Misbegotten, Normal) | `name`, `description`, `is_special`, `family_known`, `family_display`, `first_appeared_ic` (#3663 — nullable IC date the first of the heritage were born; CG caps age at the whole IC years since, floor 18, via `character_creation.services.age_bounds`; Misbegotten = 980-01-01; set on production through `HeritageAdmin`), `chronological_age_unknown` (#2756 — Sleepers: CG leaves `ic_birth_year` null; everyone, the player included, sees "Unknown") |
| `Gender` | Canonical gender identities | `key`, `display_name`, `height_shift_inches` (inches added to both ends of every height band for this gender), `is_cg_selectable` (#4022: off for rows staff keep for NPCs or disguises; CG lists and accepts only rows with it on; a sheet with no gender is the unknown case, and the old unread `is_default` flag is gone) |
| `Pronouns` | Canonical pronoun sets (decoupled from gender) | `key`, `display_name`, `subject`, `object`, `possessive`, `is_default` |
| `MoodOption` | Curated declared-mood states (#2994) | `name`, `description`, `sort_order`, `is_active`, `condition` (#5614: the hidden condition a declared word lays; blank for a plain word), `fatigue_category` (#5614: mental or social; set exactly when there is a condition) |

Appearance traits are NOT here: the legacy `Characteristic`/`CharacteristicValue`/
`CharacterSheetValue` models were retired (#1119) in favour of the forms app
(`FormTrait`/`FormTraitOption`/`SpeciesFormTrait`/`CharacterForm`) — see
`docs/systems/forms.md`.

**What the web sheet shows of a body (#5403).** The identity and appearance sections come from
the one appearance resolver (`forms.services.appearance`, see `forms.md`). The owner and staff
read the real character, through clothing. Everyone else reads the roster page's persona
(ADR-5403-F, above): its species, gender, age, pronouns, form traits, height band and written
description, none of them from a mask or kit worn now. `appearance.unknown_lines` names the
details lines that read `???` on look (species, gender, age, height, and eyes, hair and skin
where the shown species has them), and the web sheet shows that text on those rows. Telnet's own
sheet reads the real body. Staff may remove any persona that has no history
(`group_writer.remove_persona`); its details box, hidden-part rows and look words go with it.

## Character Data

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `CharacterSheet` | Primary character demographics, identity, and source-of-truth anchor | `character` (OneToOne to ObjectDB, primary_key), **age axes (#2756, ADR-0172)**: `matured_years` (the maturation meter), `withered_years` (curse overlay), `aging_paused`, `ic_birth_year` (nullable; chronological derives vs `get_ic_now()`), `birthday_month`/`birthday_day` (celebrated date; Sleeper waking day) + derived `biological_age`/`apparent_age`/`chronological_age` properties (the old `age`/`real_age`/`birthday` columns are retired), `gender`, `pronouns`, pronoun fields, `species`, `social_rank`, `additional_desc`, `true_profile` (OneToOne → Profile). (`marital_status` was dropped in #4232; the status derives from the kinship graph's unions.) Narrative bio (`concept`/`quote`/`background`/…) **and lineage** (`family`/`heritage`/`tarot_card`/`tarot_reversed`/`origin_realm`) are read/written through forwarding properties → `true_profile` (#1270). |
| `Profile` | The narrative bio + lineage a persona presents (#1270) | `concept`, `real_concept`, `quote`, `background`, `obituary`, `family` (FK roster.Family), `heritage` (FK), `tarot_card` (FK), `tarot_reversed`, `origin_realm` (FK realms.Realm), `beginnings` (M2M to `character_creation.Beginnings` through `ProfileBeginnings`, #3775). Referenced by `CharacterSheet.true_profile` and `Persona.profile`. `owning_sheet_or_none` is the reverse of `CharacterSheet.true_profile`, None for a cover profile no sheet owns as its real bio. |
| `ProfileBeginnings` | One origin a Profile holds, and why (#3775, ADR-0303) | `profile` (FK), `beginnings` (FK `character_creation.Beginnings`), `source` (`ProfileBeginningsSource`: `character_creation` / `recovered_memory` / `past_life`), `note`, `gained_at` (auto). Unique per `(profile, beginnings)`; a partial unique constraint allows only one `character_creation` row per profile. The set only grows - deleting a row revokes nothing. |

---

## Age on the sheet

The three age axes are in the `CharacterSheet` row under "Character Data". The identity section
gives `age` (apparent) and `birthday` to anyone who reads the real character. The owner and
staff also get `chronological_age`, `biological_age` and `withered_years`. A viewer who does not
read the real character (a masked or cover face) gets the age the face claims and no birthday. Maturation
points are in [progression.md](progression.md#stat-points-after-character-creation), decline,
Frailty and the dying window are in vitals, and the birthday digest is in tidings.

## Integration Points

- **GM tables**: an approved table update request rewrites prose through `update_profile_text`
- **Stories and game clock**: a prose version is stamped with the active `Era`; chronological age
  and the aging crons read the game clock
- **Species**: `eternal_youth` and `decline_start_age` shape aging
- **Magic**: `ThreadFilter.owner` narrows the thread list to one character
- **Currency**: Estate shows the purse
- **Societies**: Personas are the identity layer for organization memberships, reputation, and legend
- **Character Creation**: `CharacterSheet` fields are populated during `finalize_character()`; use `create_character_with_sheet()` as the blessed creation path
- **Roster**: `RosterEntry` is OneToOne to CharacterSheet; `sheet.family` links to `roster.Family` (the FK lives on `Profile`; read via the forwarding property, #1270 slice 3)
- **Species**: `CharacterSheet.species`; per-species appearance palettes live in `forms.SpeciesFormTrait`
- **Tarot**: `sheet.tarot_card` for familyless character surnames (FK on `Profile`, forwarded)
- **Forms**: `CharacterSheet.build` links to `forms.Build` for body type
- **Realms**: `sheet.origin_realm` links to `realms.Realm` (FK on `Profile`, forwarded)
- **Scenes**: `Persona.character_sheet` FK links sheets to their personas; `sheet.primary_persona` accesses the PRIMARY
- **Vitals**: `CharacterVitals` is OneToOne to CharacterSheet

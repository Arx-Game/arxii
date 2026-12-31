# Worship & Ceremonies

**Status:** Core slice SHIPPED (#2355 worship foundation + #2289 ceremonies/funerals, 2026-07-13);
Seance (#2393), Miracles/divine intervention (#2360), item legend value (#2359), Wedding (#2358/#2999
incl. wedding-consent/coronation/divorce, 2026-08-15), and post-CG public conversion (#2361) have
since shipped too — see below.
**Depends on:** Skills/Checks (Rites + aspects), Secrets, Consent, Clues, Renown/Legend,
Vitals (#2287 ghost containers), Events/Scenes (optional chassis)

## What's built

- **Worship foundation (#2355):** `WorshippedBeing` (gods as authorable data, vast
  `resonance_pool`, rare `avatar_sheet` — ADR-0132), `WorshipTradition` → Rites
  specialization bridge, `WorshipGrant` ledger, `DevotionStanding` (one-way PC→god
  favor), `WorshipDeclaration` (CG public + secret worship; secret mints a Secret;
  `public_is_sincere` heart-vs-lip-service flag, #2361).
  Rites skill + 4 tradition specializations (PLACEHOLDER names), Ceremony Rites
  CheckType (a Faith check since #5669) with the Devotion aspect (Path of the Chosen's edge), God's Favorite
  Princess/Prince/Chosen achievements (top-devotion reach/tie per being).
- **Ceremonies (#2289):** framework (`CeremonyType` rows: Funeral full handler,
  Blessing/Sermon renown-only, Seance third ghost-window handler #2393, Wedding
  marries the honorees, with or without a Betrothal #2358/#2999/#4232, Conversion
  repoints public worship
  #2361) with open/offering/speech/finish/abandon actions,
  telnet `ceremony` family, read API + game-view room card. Funerals re-open the
  ghost's emit window (third ADR-0131 container), award posthumous prestige through
  the legend engine (officiant lesser cut), feed the being's pool from sacrificed
  items (with item legend value carried into the honoree deed, #2359), and invoke
  the `execute_will` NO-OP seam (#1985 fills it). Twisted rites
  (secretly serving the officiant's hidden god) leak consent-gated clues. Corpse
  gear routes through steal unless the dead player's friends list trusts the taker.
  Bounded abandonment via the hourly `ceremonies.auto_abandon` sweep.
- **Meaningful items, slice 1 (#4500, phase 6a of #4462, 2026-10-20):** a sacrifice or ceremony
  offering counts by what the item means to the one giving it up, never by price. Built: the
  `item_meaning` reader (carried, gift, heirloom, own work, made by a tie), `set_item_holder`
  / `held_since` / `holding_event`, `pair_tier`, the sacrifice check (eased per meaning
  point, outcome sets the SACRIFICE award, weekly limit shared with ceremonies), soft-destroy
  of given-up items with the purge sparing designs, `OfferingSignal` records, the GM's
  steward-panel sacrifice detail and the pledge card credits. Removed: every price path
  (`sacrifice_value_per_favor`, `offering_prestige_per_value`; the two ceremony numbers were
  renamed per meaning point). Not built (slice 6b of #4462): worn pieces counting at
  invocation, resonance fed, keepsakes, trophies, requested items.
- **Meaningful items, slice 2 (#4512, the commission loop of #4462, 2026-10-20):** built: the
  Commission Crafting form's Name, Description and permanent Dedicate to (designer credit only
  when the commissioner writes text, never over someone else's words), making for someone and
  working a held item in (`ItemLineage`, `craft create ... for= from=`), the designed-by-you,
  made-for, made-from and shown signals in `item_meaning`, examine credits ("Made by X for Y.
  Designed by Z. Facet work by W.", sources and destroyed pieces marked gone), the item admin's
  Dedication, Lineage and meaning rail, the web `CommissionDialog` and the Made for and Worked
  from fields on the crafting dialog. Still to build (slice 3 and 4 of #4462): worn pieces
  counting at invocation with resonance fed, keepsakes, trophies, requested items.
- **Meaningful items, slice 3 (#4520, what she wears of #4462, 2026-10-20):** built: worn pieces
  carrying a facet a being favors ease an invocation and raise the earning rate with it by
  their meaning points (`worn_meaning`; per-facet `invocation_ease_points` and
  `earning_bonus_percent` on the Being Service builder's favored-facets table with a
  suppliers and worn-ease side panel; at most `worn_items_counted` pieces, each capped at
  `worn_item_max_points`, all ease capped at `invocation_meaning_ease_max`), the resonance
  fed signal in `item_meaning`, the Call on favor picker's worn-piece table and telnet
  `invoke <being>` lines, and the `FavorInvocation` snapshot (`InvocationPiece`) behind the
  staff invocation page. A bought piece with no other history counts for nothing.
- **Meaningful items, slice 4 (#4530, the last of #4462, 2026-10-21):** built: `Keepsake`
  (a tie, one of the keeper's deeds, a being, an organization, a person or a place, in the
  player's own words, scored by its subject after a wait and never by the words; actions
  `keepsake_declare` / `keepsake_release`, telnet `keepsake`, the item panel's form, the admin
  with a computed rail); trophies (an item a Success mission run or a won stake grants is
  linked to the deed it was won on, `link_trophy`, counted by the deed's legend, "Trophy of
  <deed>" on examine); requested items (`RequestedItem` on a pledge or a tier 1 or 2 rite,
  cheap by rule, easing the sacrifice or the rite's roll without a botch, on the pledge
  card and the Being Service builder with a supplier panel); items given up during a rite
  and a pledge's closing rite easing its roll (`rite_ease_per_point`); keepsakes of the being
  she carries and its Relic (`Relic.invocation_points`) easing the call within the meaning
  cap, in the picker, `invoke` and the staff invocation page; the giver's own line on a
  sacrifice (`CeremonyOffering.player_line`, telnet `sacrifice ... line=<line>`, the dialog's
  field), heard in the room verbatim after the system line. **#4462 is complete.** Not built,
  by design: a replica made from a kept design (a later feature).
  Keepsakes stay as ruled by the owner (removable later if they turn out redundant); a
  requested item is a scavenger-hunt errand, and making those GM-assigned and real-time
  paced is a later direction.
- **Worship rites & rewards (#3777, 2026-09-16):** tiered rites over the pantheon
  foundations (#3776). `RiteKind` (1 Devotional / 2 Demanding / 3 Perilous) is the shared
  catalog; each being instantiates its own `WorshipRite` (flavor, check type, one of its
  own `BeingResonance` rows); `WorshipRiteTierAward` pays resonance and favor per (tier,
  outcome), three tiers tuned once for every god. A tier 1 or 2 rite is a scene act
  (`perform_worship_rite`, `PerformWorshipRiteAction`): 1 AP per tier plus a little social
  fatigue, the rite's check with the tradition specialization, then the award; a FAVORED
  resonance, the being's feast day and birth favor each double it. Devotion from a rite
  lands once per game week per character, resonance every time, so repeats stay fine for
  RP. Tier 3 is the existing Ceremony machinery: a RITE `CeremonyType` carries the rite
  and the officiant's Rites roll pays it at finish; participants earn through
  dramatic-moment tags. Offerings carrying a facet the being favors are credited at a
  config multiplier on the pool grant and the devotion bump. `Relic` names a specific
  sacred `ItemInstance` of a being (dashboard surface in #3780). Every magnitude is
  PLACEHOLDER; the event/contest mechanics a tier 3 rite might wrap stay out of scope
  (#3770).
- **Shrines & temples (#3778, 2026-09-16):** places of worship as sites a rite is
  performed at, over #3777. A **shrine** is room-level and personal: a new SHRINE
  `RoomFeatureInstance` kind reusing Sanctum's one-feature-per-room and soft-delete
  machinery, with a `ShrineDetails` sidecar (being, founder, `consecration_points`);
  founded by the room's holder (`found_shrine`, action `shrine_found`), never bought or
  built as a project. A **temple** is building-level and institutional: a
  `TempleDedication` on the `Building` itself, one active per building, covering every
  room under the building's area node with no per-room duplication; dedicated by whoever
  holds the building (credited owner, area holder, or that holder's org leader;
  `dedicate_temple`, action `temple_dedicate`). A rite of the site's own being is boosted
  by the site's tier bonus (`ConsecrationTier` ladders per scope, shrine and temple
  additive, so a cathedral's inner altar stacks) and consecrates the site by its tier in
  points; a site of another being does neither. Every magnitude is PLACEHOLDER and the
  ladders are authored rows, reconcilable with a general location-intensity system
  (#3771) later.
- **Prayers & visions (#3779, 2026-09-16):** Arx 1's freeform prayer revived, split from the
  mechanical rites. A `Prayer` is a plain log of a character's words to a being (`pray`,
  telnet `pray <being>=<words>`), one of the few freeform channels straight to staff, with
  no effect of its own. Three independent, stackable conditions make one count: dire straits
  (Soulfray active, or health in the knockout band) runs the divine-intervention check on the
  NEAR_DEATH trigger, the wire `MiracleTrigger.NEAR_DEATH` had waited for, narrowed to the god
  prayed to; at a shrine or temple of the being, AP spent praying earns favor up to a weekly
  limit (#4349; it was the first prayer of the game week, flat); and a GM may answer with a
  `Vision`. A vision is first-class prose from a being (`send_vision`, staff action
  `vision_send`, the sheet's Send-vision composer beside the character's recent prayers),
  with `reveal_source`, an optional Codex clue handed over on the spot, an optional episode of
  a story the recipient is in, delivered through the narrative system's VISIONS category with
  the one treatment reserved for visions: `|G[VISION]|n` on telnet, its own `vision` feed lane
  and the sheet's emerald `VisionCard` on the web. Rarity is the GM's restraint, not a rule.
  Every magnitude is PLACEHOLDER. The near-death read is a light touch on TehomCD's
  Soulfray/vitals domain, flagged on the PR.
- **The Codex reads the editor (#4198, 2026-10-08):** a deity's Codex entry carries what
  the editor authors - domains, names, feast days with their date and story, cards
  (upright or reversed: `BeingTarotCard.is_reversed`), favored and associated resonances,
  facets, and relationships as links, each god telling its own side
  (`BeingRelationship.story_from_a`/`story_from_b`) - through the Codex's companion
  registry (ADR-4198), gated as the prose is. Every IC date now reads
  "Masquing 18 (10/18)".
- **Deity Editor (#3780, 2026-09-16):** the staff surface over the whole stack, at
  `/staff/pantheon`. A tile grid sorted by resonance pool (the number beside each name),
  searchable by name or nickname, filterable by Codex tier; "+ Add God" opens the edit
  page. The edit page is one long page, never a wizard: collapsible sections (Identity,
  Theonyms, Portfolio with resonances and favored facets, Feast Days, Tarot Cards, Relationships,
  Visibility, GM Notes) with a highlight dot while an optional field is unfilled, no explainer
  copy anywhere (each "+ Add" carries its explanation as a hover tooltip), saved live with no
  draft gate pre-launch. Visibility is the linked Codex entry's tier: Public, Obscure (known to
  one organization's membership through the new `OrganizationCodexGrant`, the bridge #3776
  deferred to implementation), or Secret. The per-being tracking dashboard puts the pool and
  "Send Vision…" together in the header and tabs Overview, Worship (contributors, offerings
  and most devoted on one page), Temples & Shrines, Prayers (dire / act of devotion / answered
  badges), Visions, Relics, and Codex Entries (the being's page, its prerequisite chain and
  the entries its visions' clues open, with which clue unlocks each). Only Dan and TehomCD use
  it; density over hand-holding.
- **Miracles / divine intervention (#2360):** gods spend `resonance_pool` on authored
  `Miracle` effects, plus faith-colored Audere Majora crossing variants. Until #4349 a
  high-devotion PC in danger was rescued automatically, the same way every time.
- **Scaled worship outcomes (#4349, ADR-4349) [BUILT & WIRED]:** divine intervention is one
  graded roll, made by whoever prays (the fallen character, an ally praying for them, or the
  being itself at a very high favor threshold) at the invocation difficulty. A botch is a
  backfire on the one praying, a Failure goes unanswered (or sends a sign), a Partial Success
  draws a lesser answer from the being's intervention pool, a Success is a rescue and a
  Critical Success the bigger miracle. A rescue spends favor, a weaker answer leaves favor
  owed (earned base favor pays it first), every roll sets a minimum wait, and higher favor
  softens both; the faith niche is botch immunity on the Faith check category (#4386), which
  staff author, plus favor and favor invocation modifiers. Built with it: officiant favor and a
  Chosen's anima come from award rows by the Rites or ritual result (and the anima ritual's
  result now says what the patron added), and holy-site prayer earns favor by the AP spent up to
  a weekly limit. Staff author the intervention pools, the bigger-miracle rows, the Faith check
  category and the new award rows' other tiers. Left to the symbolic-item design: weighting
  ceremony offerings by what an item means. The Deity Editor's own pool field is not built; the
  being's admin page carries it.
- **Post-CG public conversion (#2361):** a `CONVERSION` ceremony repoints
  `WorshipDeclaration.public_being`, via either a PC-officiated rite the convert
  must accept (`WorshipConversionOffer`, mirrors the Seance offer — player-reachable
  through REST `/api/ceremonies/conversion-offers/`, the telnet `accept conversion`/`decline conversion` commands,
  and the web `ConversionOfferBanner`/`ConversionOfferDialog`, all mirroring the
  Seance offer's own delivery surfaces) or a self-officiated solo rite (no other PC
  needed). The heart-vs-lip-service choice (`public_is_sincere`) is private,
  owner/staff-only; the web dialog carries the choice as a Switch, telnet acceptance
  is always sincere. The deed rides the existing #1464 scandal fork — no bespoke
  social-consequence mechanism. Secret-faith retarget/shed (the draft spec's Decisions
  4/5) was scoped OUT of this pass: an old secret faith's `Secret` row is proven
  untouched (a no-op), not built into a retarget/shed service or a new secret-side
  Action — flag as a possible follow-on if play surfaces demand for changing a
  *secret* faith post-CG.
- **Favor with beings, slice 1: invoking favor (#4333, #4353):** a character with favor above
  zero calls on a being before a check (a mission option or group pick, a scene self-check or
  answered check call, a scene social action). An invocation check rolls first: Daunting
  eased by the Chosen ease, the favor eases and favor invocation modifiers from any source
  (distinctions, conditions, crafted items, covenant roles), never below Trivial; its outcome
  sets the bonus on the check (`FavorOutcomeAward`, labelled "<being>'s favor"). Favor is
  never spent; three uses per being per game week, failures included. Room and mission log
  lines name the being (a secret faith's do not). Every favor source now earns at the earning
  rate (100% + 100% for the being's Chosen + favor earning modifiers). Web picker beside each
  check, telnet `invoke` and `invoke=<being> [line=<line>]`, Devotion config admin, the
  Distinction Builder's favor targets. ADR-4333-A.
- **Favor with beings, slice 2: pledges and sacrifices (#4333, #4362):** a character pledges
  to a being (one of its authored pledge types: a favor target within a span of game weeks,
  with an optional prayer); every favor they then earn with it counts, and the pledge card
  lists each credit with its calculation. Deeds (resonance grants the being favors, 100%, or
  is associated with, 50%) earn favor only while a pledge is open, capped at 8 base a week;
  sacrifices at the being's shrine or temple earn 1 base per 10 value, doubled for a favored
  facet. Reaching the target does not close the pledge; its closing rite does, paying the
  closing award for its outcome in place of the rite's own; a first failed close leaves one
  retry. A lapse at half the target or more pays the Partial Success award. Web (sheet card
  and dialogs, the room's holy-site line), telnet `pledge` and `sacrifice`, the Being Service
  builder. ADR-4362.
- **Favor with beings, slice 3: answers at the close (#4333, #4374):** a closing rite that
  resolves a pledge draws one answer staff wrote ahead for the being at the rite's outcome
  tier (the pledge type's own first, then the being's general ones, falling to lower tiers)
  and delivers it as a vision: delay, answer text with one line per sacrificed facet, the
  fact and its clue (Success and above only), the cost and its consequences, the follow-up
  and its clue (Partial Success and above). Onlookers see the answer's onlooker line after
  the rite line. When the being's worship pool cannot pay, the answer is held and the daily
  tick sends it once it can; staff see held answers on the Deity Editor. A lapse never
  delivers one. The Answer builder admin page authors them. ADR-4333-B (amends the Vision
  rule).
- **Favor with beings, slice 4: stewards (#4333, #4416):** staff assign a being to a Senior
  GM's table (refused for a being that shows a god sign: a public codex entry, a public worship
  declaration, a Chosen outside the table, a temple; a secret faith is not one). Only the
  table's members pledge to, invoke, pray to or sacrifice to it, a member's sacrifice needs no
  shrine, and the table GM writes its pledge types and answers on the table page's Beings tab.
  A closing rite of a pledge to it goes to the table GM as a being answer prompt: one of the
  being's answers at or below the tier, or on Success and above the GM's own text with a clue
  its answers already link. Dismissing it, or leaving it past the configured days, draws an
  authored answer, so the GM's own text is the rare case. Web (table page and the scene GM
  queue), telnet (`gm prompt answer`) and admin (the steward inline). ADR-4333-C.
- **Favor with beings, slice 5: answering live (#4333, #4442; completes #3298):** a rite
  performed in a scene a GM runs prompts that GM (not the performer's own player, not a GM who
  muted Being answers, never for a pledge's closing rite). The panel in the scene queue lists
  the being's general answers at or below the roll and its miracles; a miracle the character
  cannot receive (favor, the being's pool, the intervention cooldown) is greyed with the reason.
  The GM sends one answer or one eligible miracle, or sends nothing. A being answers a given
  character live at most once per game week, answers and miracles together. Only a GM level
  with `may_adapt_answers` can edit an answer's text; the clue, cost and follow-up are never
  editable. The miracle check is now one helper shared with the automatic intervention. Web
  (queue panel), telnet (`gm prompt answer`) and admin (the level's `may_adapt_answers`).
  Next slices of #4333: rituals, Mysteries. Favored facets on worn items moved into the
  meaningful-items design (#4462 slice 3, #4520; built 2026-10-20).
- **Pacts with beings (#4341):** a being's pledge can carry a pact offer. Closing the pledge
  with "close and accept the pact" signs it when the closing rite resolves at Success or
  better, and the being becomes her patron (a PACT patronage; a Chosen's own patron stays
  Chosen). The pact asks for favor earned with the being every period and may record custom
  promises; its staged condition's first stage is the everyday benefit. A met period eases
  the condition; a short one raises it, and reaching a worse stage first rolls that stage's
  resist check, eased by her favor band, with the tier deciding how far it moves. The last
  stage ends the pact in breach (patronage released, the stage's settle pool against her
  alone, the being's closing text and an optional room line). She can renounce it; either
  way the first stage's benefit ends with the pact and the cost eases out each period until
  gone. While it holds she gets the being's bond
  ultimates at Audere and can bring it into a fight. Web pact card and pledge offer,
  telnet `pact`, `pact/renounce`, `pledge/close/accept`, and a Pacts section on the Being
  Service builder. Built with it: the Chosen bonuses moved onto a designated Chosen
  distinction's effects on "your patron" favor targets, so a pact holder never gets them
  (ADR-4341), and the technique picker (`manifest`, the Spellbook panel) that lets a player
  choose which bound being or companion a technique brings. Next, each its own issue:
  follower pacts (#4437), spirit companions (#4438), commitments that trigger on their own
  (#4440). System doc: `docs/systems/pacts.md`.
- **A being leads a Court (#4439, ADR-4439-A).** The rule that a being cannot lead a Court is
  gone. A being with an avatar sheet may be a Court master, and the avatar sheet is the master.
  A being with no avatar cannot. A Chosen may serve her own patron's Court, and the Chosen
  bonuses, the Court powers and a being pact all stack. The only gate is power: the Covenant
  admin refuses a master at power tier 1 (primary class level 5 or lower, no level counts as 1),
  because no servant could be sworn in. The Court's induction gulf reads the same tier. Still
  authoring: the avatar's class level, Court roles and the NPC role that gives the Court's
  missions.

## Not built (filed)

- Coronation ceremony type + divorce/murder prestige hits for Wedding (#2358)
- **Marriage without a betrothal (#4232, 2026-10-14):** a betrothal is optional for
  everyone; a consented WEDDING with none records the `Union` alone
  (`kinship.record_marriage`), a betrothal adds its pact, terms, tier prestige and
  `wed_at`. Staff add and end a marriage from the Kinsperson admin page's Spouses
  section; `CharacterSheet.marital_status` is dropped and telnet `sheet` derives the
  status from the unions (`kinship.marital_status_of`). Marriages are one to one and
  one at a time: a wedlock union holds exactly two, a marriage ends by death or
  dissolution before either party marries again, and ended unions stay as the record
  (`binding_marriage_of`, `MARRIAGE_MEMBERS`). ADR-4232.
- **Wedding consent + Coronation + divorce prestige (#2358, 2026-08-15):** WEDDING
  solemnizes a pre-existing `Betrothal` at FINISH, gated on a `WeddingConsentOffer`
  per spouse honoree minted at ceremony START (both must ACCEPT; a DECLINE aborts the
  whole ceremony) — replaces the earlier idea of gating consent at `propose_betrothal`.
  CORONATION solemnizes an already-held `Title` (no title-passing mechanics; one-off
  per (honoree, title) via the `Coronation` record). `initiate_divorce` — either spouse
  ends a living `Union` unilaterally; both take a personal deed-prestige hit, the
  initiator steeper. Neither ceremony type mints extra flat prestige; event grandeur
  (#2357) is the intended payoff lever once it lands.

## Not built (filed)

- **Discovered spouse-murder prestige hit** — the mechanism
  (`apply_spouse_murder_penalty`-shaped service, larger than the divorce penalty) is
  deliberately not built: the justice app has no victim FK on any crime model, so
  "this conviction's victim was the convict's spouse" cannot be derived. Building that
  linkage is a justice-app design question with its own blast radius, not a #2358
  side effect.

## Not built (filed)
- Event grandeur / prestige-wealth investment for once-in-a-lifetime events (#2357 —
  the events roadmap's reserved EventModification slot)
- Generic RP turn-queue (#2356)
- Wills & estates (#1985 — the funeral seam's other half)

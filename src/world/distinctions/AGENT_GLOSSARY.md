# Distinctions glossary

**Distinction**:
The catalog definition of a character advantage or disadvantage (`Distinction`) — a rankable, costed trait that mechanically modifies stats, rolls, or abilities via its `DistinctionEffect` rows. Not a per-character record; see CharacterDistinction.
_Avoid_: perk, feat, trait (too generic — see `traits` app for the separate stat system)

**CharacterDistinction**:
The per-character record of an acquired Distinction — its rank, origin, and optional secret relocation (`secret`, a plain FK since #4528: a secret holds many, a distinction sits in one; staff tick them from the secret's side). The unit every acquisition source (CG or in-play) ultimately creates or updates.
_Avoid_: distinction grant (that names the act, not the record), character trait

**Origin**:
`CharacterDistinction.origin` (`DistinctionOrigin`) — the acquisition's **first-acquisition provenance**, stamped once at creation and never rewritten by a later rank-up. A distinction originally earned via `ENDORSEMENT_THRESHOLD` keeps that origin even after a GM manually ranks it up. Distinct from `source_description` (a free-text audit note on the same call). Values: `CHARACTER_CREATION`, `GAMEPLAY` (vestigial — no writer assigns it), `GM_AWARD`, `ACHIEVEMENT_AUTO_GRANT`, `CONSEQUENCE_POOL`, `ENDORSEMENT_THRESHOLD`.
_Avoid_: source (ambiguous with `source_description`), latest touch, last-granted-by

**Acquisition seam** (`grant_distinction`):
The single service function every in-play (post-CG) Distinction grant or rank-up calls — the only writer of `CharacterDistinction` outside CG finalization and Django admin. "Acquisition" covers both a brand-new grant and a rank-up of a held Distinction; both go through the same call.
_Avoid_: award function, grant handler

**Distinction Exclusion**:
A mutual-exclusion (`Distinction.mutually_exclusive_with`, a symmetrical self-referential M2M, not a separate model) or variant-sibling conflict that blocks acquiring a Distinction the character already effectively holds one side of. Enforced at CG draft time (a locked offer, #3675: `offers_for` flags the conflicting choice `is_locked` with a `lock_reason`, it never picks) and, separately, by the acquisition seam's `check_distinction_exclusions` in play (raises `DistinctionExclusionError`, which every in-play caller but the GM-award path catches and skips rather than failing the surrounding operation).
_Avoid_: conflict (use in prose, not as the canonical term), incompatibility

**Rank size** (#4660, ADR-4660-A):
`DistinctionEffectRankSize` — the size a sized `DistinctionEffect` has from one rank up, on
the `ModifierSize` ladder. Rank 1 is the effect's own `modifier_size`; a rank with no row keeps
the nearest lower one. On checks a distinction's rank steps the size of each effect this way and
never multiplies its value. Say "steps up a size", never "scales" or "multiplies".
_Avoid_: rank multiplier, size per rank flag, tier.

**Presence rule** (`SocialFatiguePresenceRule`, #5381):
One row on a card: how much more or less social fatigue the card's holder pays by how many
other played characters are in the room, as four signed percents on the cost (alone, for
each other, least, most). Extrovert and Introvert each have one. It is added to the fatigue
cost levers and read only for the social pool.
_Avoid_: crowd modifier, headcount bonus, presence lever (a lever is one number on a modifier
target; this row moves with a count).

**Cover story** (`CharacterDistinction.is_cover`, #4872):
A held card that grants nothing, written at creation in a secret answer's place so a
stranger's sheet lists it where the secret is absent. Never a Secret itself.
_Avoid_: fake distinction, decoy.

**Person card** (`Distinction.asks_figure_name`, #4872):
A card whose whole mechanics are a figure (Rival, Capable Mentor, Imaginary Friend); the
player names them when picking it and the name is the pick's notes. _Avoid_: NPC card,
companion grant (an asset grant is its own sidecar).

**Offer** (#3675):
Not a `distinctions` app concept: CG-time distinction picks are gated by a
`character_creation.DistinctionOffer` row, never added directly. See "Offer" in
`src/world/roster/AGENT_GLOSSARY.md`, which holds the Character Creation
domain's own vocabulary (offer, opener, arrives as, chapter, tradition state,
standard lines, schooling line, closed by route, and since #3709 enemy reason,
Appearance section, first look, held, awards, add from a table).

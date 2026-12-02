# ADR-5394: The magic check rolls the Path's stats and skill

Every new character used to choose a stat and a skill in character creation (the Anima Check). Finalize turned that pair into a check type of her own, and every technique she used rolled it ahead of the technique's template check (ADR-0096). The owner ruled on 2026-12-01 that this design is abandoned: "the anima check that is in CG is dated and is no longer used", and "we plan for every technique to use one of those magic skills, and then a stat also specific to the path for a magic check". We decided that a character with a current Path rolls one shared check type named "Magic Check" (`world.magic.seeds_cast.get_magic_check_type()`). That check type holds no trait row and no aspect row. The roll adds its traits when it is made (ADR-4450): the technique skill, and one term at full weight for each stat on the Path (`Path.stats`). The technique skill is the technique's own skill, else the skill of its casting style, as ADR-5002 already ruled. A character with no Path still rolls the technique's template check and the technique skill. A technique that enhances a social scene action still rolls that action's own check plus the technique skill, with no Path stat, as before. A Path whose stat staff have not set rolls its magic check without a stat. The roll is called the magic check in every new text, because the owner retired the older word: "'Casts' is really a bad term now and dated." Existing code names such as `resolve_cast_check` keep their spelling.

**What character creation does.** Creation asks for no stat, no skill and no ritual name. Finalize and staff Grant magic write no anima ritual, because "we have an anima ritual that players will define post CG as part of an onboarding tutorial for magic" (#5210). The Path's skill starts at 10 (`PATH_SKILL_START`), and the training pool raises it: "The Path skill starts at 10, they can raise it higher if they wish." The Path card and the sheet name the stats and the skill the magic check rolls. `provision_player_anima_ritual`, `change_anima_check` and the per-character check type stay for the ritual's own roll. No magic check reads them, and no production code creates a ritual until #5210 builds the onboarding step.

**A Path holds a list of stats.** `Path.stats` is a many-to-many to `Trait`, limited to stats, because the owner ruled that a Path gains a stat at each stage: "Level 1-2 paths have 1 stat ... Level 21 paths gain one, so 6". The five starting Paths hold one each, and later stages (#5384) need no second migration. A many-to-many is saved after its row, so no database constraint can count it. The Path admin form refuses more stats than the stage number and allows fewer, since fewer means the stat is not decided yet. The Required content dashboard lists every active Path whose number of stats differs from its stage number (`path-stat-counts`). Staff set each starting Path's stat in admin, and no migration writes it.

**What follows from the stat being a term.** A check type does not keep a term, so three readers of "the stat of the roll" changed.

- A stat override (a mapped weapon) replaces the roll's one stat. That stat may be a row on the check type or a STAT-type term. The override is still ignored for a roll with two or more stats (ADR-0182).
- `act_stat(check_type, extra_traits)` reads the terms as well as the rows. A kindled deed and a pull's worth check therefore borrow the Path's stat (ADR-5308).
- An act written down for a later mark stores that stat on `RecordedAct.stat` (migration 0499), because the terms are gone by the time the mark is made.

**The magic check counts no aspect for now.** The per-character check type counted the Arcana aspect, so only the Path of Tomes had an aspect bonus on its magic. The shared check type has no aspect row and that bonus is gone. The owner set the question aside on 2026-12-02: "let's not have any of the magic skills sit under these aspects yet, I'd have to think about it". How aspects and magic skills meet is part of the subpath design in #5384.

**Rejected:**

- *A check type for each Path, kept in step with the Path's stats.* It needs no change to the check engine, and every reader of "the stat on the check type" keeps working. It is a stored copy of `Path.stats`, and the copy goes stale on any write that does not pass through the Path admin. ADR-4450 rejected a synthesized check type per character for the same reason.
- *Adding the Path's stats on top of the technique's template check.* The shared template check, "Technique Cast", already weights traits of its own: willpower as seeded, and willpower and occult on the production copy. A character on the Path of Steel would then roll those as well as Stamina and Manifestation, and the ruling names two traits.
- *Keeping the player's chosen pair.* The owner abandoned that design. It also made a character's magic depend on a ritual she no longer has when she leaves creation.
- *Counting the Path's own aspects on the magic check.* The first plan added a weight on `CheckType` for the roller's own Path aspects. The owner ruled it out for now (the quote above), so no column was added.

**Consequences.** A magic check rolls one term fewer than before: the Path's stat and the technique skill, where it used to roll the chosen stat, the chosen skill and the technique skill. Every character with a Path shares one check type, so a modifier authored on "Magic Check" reaches all of them, and a modifier on the Magic category still does (ADR-0097). Code names the check type by a string, so `world/seeds/config_prerequisites.py` creates the row before a content load (ADR-0171). A new character has no anima ritual until #5210. Daily regen is her only anima recovery until then, and a character with an appetite recovers by feeding instead. Her waiting resonance trickles are not harvested. Production disposition under ADR-0237: two schema-only migrations that add a join table (0498) and a nullable column (0499), nothing dropped, no data carried. No characters existed, so no play state was converted.

**Supersedes** ADR-0096: the personal check no longer decides any magic check.

**Amends:**

- ADR-4450 and ADR-0182: a term may carry a stat, and a stat override replaces a STAT-type term.
- ADR-5308: the act stat of a magic check is its STAT term.
- ADR-0097: a shared check type now serves the magic check, and category targeting stays.
- ADR-0136 and ADR-0203: creation asks for no Anima Check and writes no anima ritual.

ADR-5002's skill rule is unchanged.

> Status: accepted · Source: issue #5394, owner rulings 2026-12-01 and 2026-12-02 · verify against `src/world/magic/services/magic_skills.py` (`resolve_cast_check`, `cast_check_type`, `path_stat_terms`, `path_magic_skill`), `src/world/magic/seeds_cast.py` (`get_magic_check_type`), `src/world/classes/models.py` (`Path.stats`), `src/world/classes/admin.py` (`PathAdminForm`), `src/world/checks/services.py` (`_calculate_trait_points_with_override`), `src/world/magic/services/resonance_checks.py` (`act_stat`), `src/world/magic/models/recorded_act.py` (`RecordedAct.stat`), `src/world/character_creation/magic_training.py` and `src/world/character_creation/magic_writer.py`

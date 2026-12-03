# Classes glossary

**Path**:
The narrative-facing class system — a named position in a character's evolution hierarchy (e.g. "Path of Steel" evolving into "Vanguard"), tracing the journey toward greatness through acts, legend, and achievements. Each Path has a `PathStage` and a minimum level.
_Avoid_: class (reserve "class" for `CharacterClass`), career, profession.

**CharacterClass**:
The mechanical class definition — trait requirements, level tracking, and the anchor for XP-cost charts and per-stage health rates. The backend Class/Level system that underlies a character's Path.
_Avoid_: Path (the two are distinct systems), job.

**PathStage**:
The evolution-stage band of a Path — PROSPECT, POTENTIAL, PUISSANT, TRUE, GRAND, TRANSCENDENT — derived from level by fixed breakpoints (levels 1/3/6/11/16/21).
_Avoid_: tier (tier is a separate Class/Level concept), rank, phase.

**Level**:
A character's numeric standing (1–30) in a specific `CharacterClass`, stored on a `CharacterClassLevel` row; the primary class level drives health and advancement.
_Avoid_: rank, grade.

**ClassStageHealthRate**:
The authored per-(`CharacterClass`, `PathStage`) rate of health gained per character level while inside that stage band.
_Avoid_: HP curve, health table.

**Path aspect grant** (`DistinctionPathAspectGrant`, #4852, slice 6 of #4813):
A card's bonus that lands on the holder's **stronger Aspect**: the Aspect weighing most on the character's Path (`PathAspect.weight`, ties by aspect name; `character_creation.offers.strongest_path_aspect`). Capable Mentor's +5. Character creation's finalize writes it as one `CharacterModifier` on the Aspect's target, sourced to the pick with no effect template, since the Path is not known when the card is authored.
_Avoid_: path bonus (a Path's own aspect weights are not a modifier), mentor effect, conditional effect.

**Path stat** (`Path.stats`, #5394, ADR-5394):
A stat a Path adds, at full weight, to the **Magic check** of every character on it. A Path holds as many as its stage number: one for a Prospect Path, six for a Transcendent one. Staff set them under "Casting" on the Path's admin page, which refuses more than the stage number and allows fewer; a Path with none yet rolls its magic check without a stat. The Path's skill for that roll is not stored on the Path: it is the skill of the Path's casting style (`Path.style.skill`). Full entries ("Magic check", "Path stat", "Path's magic skill") are in the [magic glossary](../magic/AGENT_GLOSSARY.md).
_Avoid_: Path requirement or minimum (an entry minimum is a trait requirement, a different fact), anima stat, core trait (that is `CharacterClass.core_traits`).

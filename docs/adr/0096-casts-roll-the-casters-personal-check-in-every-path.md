# ADR-0096: Casts roll the caster's personal check in every path

**Status:** Superseded by [ADR-5394](adr-5394-the-magic-check-rolls-the-paths-stats-and-skill.md) (2026-12-02); accepted 2026-07-06 · **Issue:** #2014

> **Superseded by ADR-5394 (#5394, 2026-12-02).** No magic check rolls the caster's personal check any more. A character with a Path rolls the shared "Magic Check" check type with her Path's stats and the technique skill as terms, and a character with no Path rolls the technique's template check. Two things from this ADR still hold: every path (scene, combat round, clash, battle) resolves its check through the one resolver, `resolve_cast_check`, and the template check is a fallback and never an override. The personal check type is now rolled by the anima ritual only. `get_character_cast_check` is deleted.

Every technique cast — standalone scene cast, combat round cast, clash
contribution, and battle technique resolution — resolves its check through
`resolve_cast_check_type` (`world/magic/services/anima.py`): the caster's
provisioned personal magic check (their anima-ritual stat+skill CheckType,
#1306) always wins; an `ActionTemplate.check_type` is a fallback for
unprovisioned casters, never an override. Before this, combat, clash, and
battle resolution (`BattleTechniqueResolver.__call__`,
`world/battles/resolution.py`) read `template.check_type` directly, so every
combat/battle cast rolled the shared willpower+occult fallback and a
charm-built caster's identity was erased the moment a fight started —
contradicting the recorded design ("every caster rolls *their own* magic
check", `src/world/magic/CLAUDE.md` §Standalone Casting) and the stat+skill
tenet. Rejected alternative: template-as-override precedence (an authored
template check beating the personal check) — #1320's catalog templates
deliberately share one check_type, so no authored content relies on
per-template divergence, and an override rule would silently re-homogenize
casters again. Calibration note: the Monte Carlo tuning simulator's synthetic
party is unprovisioned and unaffected; live provisioned PCs may see win-rate
drift.

> **Amended by ADR-4450 (#4450, 2026-10-18):** `resolve_cast_check_type` was replaced by `resolve_cast_check` (`world/magic/services/magic_skills.py`), which keeps this precedence and also returns the technique skill term.

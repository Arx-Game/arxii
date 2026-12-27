# Achievements

Cross-game milestones a character earns, plus the shared surface that announces gained and lost
techniques and capabilities and fires first-ever Discovery ceremonies. Code in
`src/world/achievements/`; terms in its `AGENT_GLOSSARY.md`; ADR-0061 and ADR-0202.
The app guide `src/world/achievements/CLAUDE.md` covers reward application, the group-grant and
display rules, and titles.

## Models

| Model | What it holds |
|---|---|
| `StatDefinition`, `StatTracker` | A named counter (dot-separated key) and one character's value of it |
| `Achievement`, `AchievementStatRequirement` | The milestone and its stat thresholds |
| `Discovery`, `CharacterAchievement` | Who earned it first, and every earner |
| `RewardDefinition`, `AchievementReward` | The reward catalog and what an achievement grants |
| `PersonaTitle` | A title on a Persona, from a reward or from a Legend deed |
| `ConditionStatRule` | A gained condition increments a stat |
| `DiscoverableContent` | Abstract base adding `discovery_achievement`: `Technique`, `CodexEntry`, `ConditionTemplate`, `ComboDefinition`, `ThreadPerk` |

A covenant sub-role also has a `discovery_achievement` column, through
`AbstractSpecializedVariant`. `StatDefinition`, `Achievement`, the requirement and reward rows and
`ConditionStatRule` are content models (`core_management.content_export`).

## Entry points

- Stats: `character_sheet.stats` (`StatHandler`), `increment_stat`, and
  `increment_stat_for_group` for a moment several characters share (its caller is combat
  encounter completion, through `increment_combat_counter_for_group`).
- Grants: `grant_achievement`, the one seam, which drops sheets that fail
  `can_earn_achievements`. It applies rewards and the stories hook but sends no message.
- Announcements (`discovery.py`): `announce_access_change`, `fire_first_discoveries` (the
  ceremony half alone) and `announce_achievement`. A first-ever earn is announced to every active
  player character, any other to the earners. `Achievement.notification_level` is returned by the
  API and is not read when a message is sent.
- Titles: `maybe_grant_deed_title` for a Legend deed.
- API: `/api/achievements/achievements/`, `/api/achievements/character-achievements/` and
  `/api/achievements/persona-titles/?persona=<id>` (persona required, newest first).

## Integrates with

Magic, codex, conditions, combat and covenants (discoverable content and stat increments),
narrative (`ABILITY` messages), roster (current tenure decides who may earn), mechanics,
societies and distinctions (BONUS, PRESTIGE and DISTINCTION rewards), stories
(`on_achievement_earned`).

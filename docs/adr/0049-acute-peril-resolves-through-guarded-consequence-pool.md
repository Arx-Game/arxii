# Acute peril resolves through a guarded consequence pool, never unconditional death

When a downed character's Bleeding-Out condition reaches terminal stage — or goes unrescued after an
abandonment window — the outcome is resolved through an authored `ConsequencePool` (`bleed_out_terminal`,
`abandonment_enemy`, `abandonment_pvp`, or `abandonment_environmental`) via the shared
`_resolve_peril_via_pool` core, never via an unconditional `_mark_dead`. A PC attacker structurally
cannot produce a death candidate (the `die` / `character_loss` consequence is excluded before selection
— ADR-0023 extended from encounter-creation to the death layer itself). Abandonment resolution is
action-driven: the N-beat grace window (`SceneRoundDefaultsConfig.abandonment_grace_rounds`) counts
elapsed `round_number` beats, never wall-clock time (ADR-0004 extended to the dying state). Plummeting
is exempt from the hold/abandonment logic — a fall is environmental and self-completing, so its
descent always advances; we rejected pulling it into the same involved-party-hold model as Bleeding Out
because no "hostile party" or "rescuer" concept applies to gravity.

**Amended (2026-10-18, ADR-4418):** the death gate is no longer "any PC source refuses death".
`death_is_permitted` refuses a PC source only against a PvP-protected victim (a player
character, or any non-story-NPC character with a roster entry); a PC can kill a story NPC,
whoever plays it, and `select_abandonment_pool` uses the enemy pool for that victim.

**Amended (2026-12-23, ADR-5664):** peril with no attacker (a fall, a poison, a trap, a dream) can
now end in death. `death_is_permitted` no longer refuses a missing source. It refuses a death with
no attacker when the character's player is disconnected, and a fall the player did not act against
stops at 1 health.

> Status: accepted · Source: #1479 · Extends: ADR-0023, ADR-0004

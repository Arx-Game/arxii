# Action Points System

Time/effort resource economy with current/banked/maximum pools, modifier-adjusted regeneration via cron, and race-condition-safe operations.

**Source:** `src/world/action_points/`

---

## Models

### Configuration (SharedMemoryModel - cached)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ActionPointConfig` | Global AP economy settings (only one active at a time) | `name` (unique), `default_maximum` (default 200), `daily_regen` (default 5), `weekly_regen` (default 100), `is_active` |

### Per-Character Pool (SharedMemoryModel - cached)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ActionPointPool` | A character's AP pool with current/banked/maximum | `character` (OneToOne `CharacterSheet`), `current` (default 200), `maximum` (default 200), `banked` (default 0), `last_daily_regen` |

---

## Key Methods

### ActionPointConfig (Class Methods)

```python
from world.action_points.models import ActionPointConfig

# Get the active configuration (returns None if no active config)
config = ActionPointConfig.get_active()

# Convenience accessors (fall back to hardcoded defaults if no active config)
ActionPointConfig.get_default_maximum()  # 200 fallback
ActionPointConfig.get_daily_regen()      # 5 fallback
ActionPointConfig.get_weekly_regen()     # 100 fallback
```

### ActionPointPool

All mutating methods use `select_for_update()` to prevent race conditions.

```python
from world.action_points.models import ActionPointPool

# Get or create pool for a character (uses active config defaults).
# None for a character with no sheet (GM or staff puppets, companions): no AP economy.
pool = ActionPointPool.get_or_create_for_character(character)

# Check affordability
pool.can_afford(50)  # True if current >= 50

# Spend AP from current pool
success = pool.spend(50)  # Returns bool

# Unbank AP (return banked to current, capped at effective maximum; excess is lost)
actually_restored = pool.unbank(30)  # Returns int (actual amount restored)

# Consume banked AP (when a teaching offer is accepted -- removes from banked, not returned to current)
success = pool.consume_banked(30)  # Returns bool

# Effective maximum (base maximum + ap_maximum modifier from distinctions)
effective_max = pool.get_effective_maximum()  # Returns max(1, maximum + modifier)
```

**Regeneration is batch-only (#1509).** AP is replenished by the scheduled job
`world.game_clock.tasks._apply_ap_regen` (daily + weekly), which computes each pool's
modifier-adjusted regen amount and effective maximum and `bulk_update`s all pools in a
few queries (skipping protagonism-locked characters). There is **no** per-pool
`regenerate()` model method — the batch job is the single regen path. (The `bank()` /
`can_bank()` deposit helpers were removed as dead code; teaching offers (codex, gift and
thread teaching) hold AP in `banked` and recover or consume it via `unbank()` / `consume_banked()`.)

### Pool Behavior Summary

| Operation | Source | Destination | Cap | Lost on overflow |
|-----------|--------|-------------|-----|-----------------|
| `spend(n)` | current | consumed | n/a (fails if insufficient) | No |
| `unbank(n)` | banked | current | effective maximum | Yes (excess lost) |
| `consume_banked(n)` | banked | consumed | n/a (fails if insufficient) | No |
| batch regen (cron) | external | current | effective maximum | Yes (capped) |

---

## Modifier Integration

The action points system reads modifiers from the mechanics system to adjust regeneration rates and maximum capacity.

```python
# Used by get_effective_maximum; the batch regen job reads the same targets in bulk
pool._get_ap_modifier("ap_daily_regen")   # Total modifier value (can be negative)
pool._get_ap_modifier("ap_weekly_regen")  # e.g., Indolent distinction reduces regen
pool._get_ap_modifier("ap_maximum")       # e.g., Efficient distinction increases cap

# Under the hood, a ModifierTarget is looked up by name; a missing target reads as 0
from world.mechanics.models import ModifierTarget
modifier_target = ModifierTarget.objects.get(name="ap_daily_regen")
```

**Modifier Target names** (registered as `ModifierTarget` in the mechanics system under category `action_points`):

| Modifier Target Name | Effect |
|-------------------|--------|
| `ap_daily_regen` | Added to base daily regen amount (can be negative; floored at 0) |
| `ap_weekly_regen` | Added to base weekly regen amount (can be negative; floored at 0) |
| `ap_maximum` | Added to base maximum (effective max is `max(1, maximum + modifier)`) |

---

## Cron Integration

Regeneration is batch work in `world.game_clock.tasks`, over every `ActionPointPool` record. It
adds the base amount plus the regen modifier (floored at 0), up to the effective maximum. A
protagonism-locked character (terminal Corruption stage) regains nothing.

- Daily: the `ap.daily_regen` job calls `batch_ap_daily_regen`, which also stamps
  `last_daily_regen`. The stamp is for admin display; the scheduler's `ScheduledTaskRecord` is
  the timing record.
- Weekly: `weekly_rollover_task` calls `batch_ap_weekly_regen`. It is the only weekly payer
  (#5828).

---

## Integration Points

- **Mechanics**: Reads `ap_daily_regen`, `ap_weekly_regen`, and `ap_maximum` modifiers. Distinctions like Indolent or Efficient create these modifiers.
- **Teaching offers** (codex, gifts, threads): commit AP into `banked`, consume it via `pool.consume_banked()` on accept, and return it via `pool.unbank()` on cancel.
- **Cron**: The `game_clock` daily and weekly jobs call `world.game_clock.tasks._apply_ap_regen`, which batch-regenerates all pools (modifier-adjusted, capped at effective max, protagonism-lock-aware).

---

## API

- `GET /api/action-points/{character_id}/` (`ActionPointPoolView`) — self-scoped read-only
  pool: `{current, effective_maximum, banked}`. Visibility: staff, or an account with an
  active tenure on the character (else 404, the vitals-view rule). Lazy-creates the pool
  with config defaults. `current` is the authoritative "AP remaining this week" figure —
  the weekly cron tops it up additively. Feeds the web Status tab and the `sheet/status`
  telnet section (#1446).

---

## Admin

Both models registered with organized fieldsets:

- `ActionPointConfigAdmin` - Fieldsets for identity (name, is_active), default values (default_maximum), and regeneration rates (daily_regen, weekly_regen). Filterable by `is_active`.
- `ActionPointPoolAdmin` - Fieldsets for character, action points (current, maximum, banked with descriptions), and timestamps (collapsible). `raw_id_fields` for character, `readonly_fields` for `last_daily_regen`.

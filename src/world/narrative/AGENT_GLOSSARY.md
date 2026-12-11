# Narrative glossary

**Scar entry line**:
An entry line (`AmbientEmoteLine`, `parent_type="scar"`) that belongs to a Mage Scar instead of a
room or an area (#5422, ADR-5422-A). The room reads it when the scar's bearer arrives anywhere, and
the bearer may read a line of her own. Whoever wrote the scar writes it. Like every entry line it
waits in the room it fired in (**Line cooldowns**).
_Avoid_: arrival line, scar emote, aura line

**Line cooldowns**:
A room's in-memory record of when each line's wait ends (`Room.line_cooldowns`, a `LineCooldowns`
from `world/narrative/line_cooldowns.py`, PR #5505). It is never saved: a restart clears it. Entry
lines wait in it per room; a Mage Scar's bearer also waits in it, so her scars send one line per
arrival. It is the cooldown mechanism for lines; another kind of line adds a key there.
_Avoid_: last fired at, line timer

**Ambient Emit**:
A periodic room-linger flavor line (`AmbientEmit`) that fires while occupants remain in a room
rather than only on arrival — roaming atmosphere and a room-state risk telegraph are the same
row type, distinguished only by whether it carries a state gate.
_Avoid_: ambient line (that's `AmbientEmoteLine`, the entry-triggered sibling), flavor text (too generic)

**Risk Telegraph**:
An `AmbientEmit` row whose `gate_stat_key` is set, so it only fires when a room's
cascade-resolved `world.locations` stat (e.g. CRIME) clears a threshold — making a room's
current danger level legible in text before anything happens. Never spawns an encounter itself.
_Avoid_: danger flavor, warning line

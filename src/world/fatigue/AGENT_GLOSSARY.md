# Fatigue glossary

**Fatigue pool**:
One of a character's three counts of fatigue: physical, social or mental (the
`ActionCategory` values). Fatigue counts up from 0 and may pass capacity.
_Avoid_: stamina bar, energy.

**Capacity**:
How much fatigue a pool holds before the character is Exhausted: stat terms, a level bonus
and a flat card lever. Resting does not change it (#5381).
_Avoid_: maximum fatigue, pool size.

**Endurance**:
Capacity minus fatigue: what a pool has left (#5381 ruling 54). The owner's word; no
function or column is named for it.
_Avoid_: remaining stamina.

**Regain** (#5381):
The fatigue each pool gets back every 8 in-character hours: a share of the pool's capacity
(`FatigueConfig.regain_percent`, 30). It is never a wipe.
_Avoid_: dawn reset, daily reset, regeneration, tick.

**Wipe** (#5381):
Giving a pool back all the fatigue it holds. Sleep (the first of an in-character day) and
Rest wipe. A wipe is cut by the same percent a regain is, so a condition can leave some
fatigue behind.
_Avoid_: reset, clear, full heal.

**Sleep wipe** (#5381):
The wipe a Sleep gives: once on each in-character date, and never in a fight. The date of
the last one is stored on the pool (`last_sleep_wipe_ic_date`).
_Avoid_: daily reset, well rested.

**Regain percent** (#5381):
The percent more or less of what one pool gets back, at a regain and at a wipe: a card's
lever plus every condition carrying a modifier effect on the pool's regain target
(`fatigue_regain` / `physical`, `social`, `mental`). Dismay cuts mental recovery this way.
_Avoid_: recovery rate, Dismay penalty (no code names Dismay).

**Others present** (#5381):
Every other character in the character's room that has a sheet and is being played at that
moment, an NPC a GM is playing included. The count a presence rule reads
(`others_present`). See "Presence rule" in the distinctions glossary.
_Avoid_: audience, crowd, occupants (an unplayed NPC and an item are occupants and are not
counted).

**Well rested** (removed, #5381):
The larger capacity a Rest used to give the next day. The mechanic and its columns are
gone; Rest now wipes fatigue.

# ADR-5674: In-game time that passed is read from the clock's recorded changes

To know how much in-game time has passed since a stored real moment, code asks `game_clock.services.get_ic_elapsed(start, end)`. It adds up the stretches when the clock was running, and counts each at the speed the clock had then. `GameClockHistory` already keeps a row for every pause, resume, speed change and change of date, and those rows say where each stretch begins and ends. A change of date adds nothing. Domain population, sun exposure, ties to an organization and a ghost's last day used to convert the stored moment through the clock's current anchor instead. That counted a whole pause on resume, and re-counted old time after a speed change.

*Rejected:* an in-game date stored beside each real one. It needs a column and a backfill on every table that is measured from, and the difference of two dates counts the years a change of date skips. *Rejected:* re-basing every stored moment inside the clock services. Each new feature would have to be added to a list there, and one left out would go wrong silently.

The cost: an audit table now decides game outcomes. A change to a clock that writes no row there makes every count wrong. Only the clock services may change a clock for that reason. The admin shows the clock and its history and lets staff edit neither. Whether staff may choose that domains live through the years a change of date skips is still open (#5250); the row for the change is where that choice would be recorded.

> Status: accepted · Source: issues #5250 and #5674 · verify against `src/world/game_clock/models.py` (`GameClock.get_ic_elapsed`), `src/world/game_clock/services.py` (`get_ic_elapsed`)

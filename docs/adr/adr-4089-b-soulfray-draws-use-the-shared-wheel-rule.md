# ADR-4089-B: Soulfray draws spin the shared outcome wheel by the shared rule

**Status:** accepted (owner rulings 2026-10-02 and 2026-10-03, #4089). **Related:** #924 (the
outcome wheel), ADR-4089-A (the Crossing climax ruling from the same issue).

A Soulfray stage draw hands the stage pool's rows and the row the draw selected to the one outcome wheel (#924): `deliver_soulfray_reveal` passes them to `deliver_wheel` in `src/world/checks/theater.py`. The wheel shows the stage pool's authored outcomes and lands on the selected row. Whether the wheel spins is decided by the one rule in `should_spin`, the same rule every other roll uses: it spins when any outcome can kill (`character_loss`), or when the landed success level has an outcome ticked "Spin the wheel" (`Consequence.theater`). The Soulfray Stage Builder's "Spin the wheel" checkbox therefore keeps the one meaning it has everywhere in the game. **Rejected:** a wheel whose faces vary from cast to cast.

> Superseded in part by ADR-5373-A: on the scene action path the Soulfray wheel now reaches everyone who can see the action's Interaction, not the caster alone.

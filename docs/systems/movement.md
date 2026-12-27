# Authored movement redirection (#3416, ADR-0242)

Special movement (labyrinths, one-way thresholds, doors that lead elsewhere by time of day)
is authored as flow, trigger and condition rows. No model names any particular space; see
ADR-0242. Staff author the flows and triggers in the flows authoring UI
(`/staff/flows-builder`, [flows.md](flows.md)).

## The seam

`Character.move_to` (`typeclasses/characters.py`) emits `MOVE_PRE_DEPART` itself and moves to
the payload's `destination`, which a flow may rewrite. `MovePreDepartPayload` is unfrozen for
this (`MovedPayload` is frozen). A one-shot `ndb.suppress_move_pre_depart` flag stops
`at_pre_move` from emitting the event again for the same move.

## Generic verbs

- `flows.service_functions.movement.redirect_move_to_bearer_at_stage`: land in a random room
  bearing a condition at stage N.
- `flows.service_functions.movement.redirect_move`: land in one named room.
- `world.conditions.services.advance_condition_stage`: advance a stage on an event.
- `world.conditions.services.remove_condition_by_name`.

## How a space is expressed

Depth is `ConditionInstance.current_stage`. The dwell budget per depth is
`ConditionStage.rounds_to_next`, so the arrival bound is the authored sum of that field, not a
rule in Python. Per-depth effects are `ConditionStage.on_entry_conditions`. Rooms are grouped
by depth with a condition on the room. The logic is a `TriggerDefinition` and a
`FlowDefinition`, discriminated by `additional_filter_condition`.

`flows/tests/test_authored_movement_redirection.py` builds a complete labyrinth from rows and
asserts that no `Labyrinth*` model exists.

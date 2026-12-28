# Movement: authored redirection and following

## Following someone (#6004)

`follow <person>`, `unfollow` and `ditch <person>` (`commands/follow.py`,
`actions/definitions/following.py`; the persona menu lists Follow, Stop following and Ditch).
The person followed is told and is not asked.

- **State:** `ndb.following`, a `Following(leader, persona)` in
  `world/scenes/follow_services.py`. Nothing is stored in the database, and logging out ends it
  for both sides.
- **Going along:** `Character.move_to` is the one place that brings followers. After a move
  through an exit, `settle_following_after_move` runs `TraverseExitAction` for each follower who
  was in the room, so whatever stops them alone (a lock, a bar, weight) stops them here and is
  told to them. The automatic walk of `travel` and a line of people following one another go the
  same way.
- **Never split up:** a follower's own flows still run, but they land where the leader landed
  (`ndb.led_to`), also when a flow sent the leader to a random room. What happens to the leader
  on arrival is their own: if guards take them to a cell, the followers stay in the room they
  walked into, and the following ends.
- **What ends it:** `unfollow`, `ditch`, any move of the follower's own, being unable to go
  along (being in a fight or hidden included), and the leader leaving by no exit (a portal, staff).
- **Who is not taken along:** somebody who cannot see the leader leave, somebody who followed
  another face, and somebody a block or an in-character mute closes the leader to. They are
  told nothing, since the line would give away the departure, the face or the block.
- **Masks:** a face put on in front of the other person changes nothing
  (`carry_following_to_face`, called by `set_active_persona`), so two people who mask outside a
  masquerade go in together. A face put on where the other cannot see it ends the following
  without a word, whichever of the two put it on.
- **Refusals:** the "is not receptive" line across a block or mute (`closed_request_targets`),
  and a hidden character, whose following would be announced.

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

`traverse_exit` counts the room a flow chose (`ndb.sent_to`) as an arrival. Landing anywhere
else that the exit does not lead to still reads "You cannot go that way." `travel` stops with
"Your route stops here." wherever a flow sends the walker off the route, the last exit included.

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

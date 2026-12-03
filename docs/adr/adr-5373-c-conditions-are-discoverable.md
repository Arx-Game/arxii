# ADR-5373-C: Conditions are discoverable

`ConditionTemplate` takes the existing `DiscoverableContent` mixin, so it can name a `discovery_achievement`. An outcome that applies a condition whose discovery achievement has no discovery yet is shown as hidden on the check card and on the wheel (no label, no name), and the first character to gain the condition earns the discovery, or the roller when that character cannot earn achievements (`_fire_condition_discovery` in `world/conditions/services.py`). From then on the outcome reads by name for everyone. The mixin and its discovery ceremony already served techniques and capabilities, so a condition joins them instead of getting a mechanism of its own.

**Rejected:** a separate "hidden outcome" flag on consequences, which would be a second discovery mechanism beside the one the game already has.

> Status: accepted · Source: issue #5373 · verify against `src/world/conditions/models.py` (`ConditionTemplate`), `src/world/conditions/services.py` (`_fire_condition_discovery`) and `src/world/checks/display.py` (`hidden_consequence_ids`)

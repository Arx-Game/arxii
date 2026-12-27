# Predicates (shared rule engine)

AND/OR/NOT rule trees whose leaves test the acting character's own state. Code:
`src/world/predicates/` (pure Python, no models). The tree grammar, the context object and the
persona rules are in the docstrings of `predicates.py` and `types.py`.

## Who evaluates rules

- Missions: `MissionTemplate.availability_rule`, `MissionOption.visibility_rule`, and the
  `qualifier_rule` of support moves.
- NPC services: `NPCServiceOffer.eligibility_rule`.
- Clues: the `eligibility_rule` of clue placements and triggers
  ([investigation_and_discovery.md](investigation_and_discovery.md)).
- Standoffs: `FactionRule.rule` ([standoffs.md](standoffs.md)).
- Tasking: `TaskTemplate.eligibility_rule`, who may issue and take a task
  ([tasking.md](tasking.md)).

## Leaves

`LEAF_RESOLVERS` in `predicates.py` is the registry:

- Character: `has_distinction`, `has_achievement`, `has_condition`, `has_capability`,
  `min_capability`, `min_trait`, `has_skill`, `min_character_level`, `has_species`,
  `has_upbringing`.
- Magic, items and knowledge: `has_thread`, `min_thread_level`, `has_resonance`,
  `min_resonance_level`, `has_item`, `has_codex_entry`, `has_completed_mission`.
- Standing: `min_npc_standing`, `is_member_of_org`, `is_member_of_society`, `min_org_rank`,
  `min_org_reputation`, `max_org_reputation`, `min_society_standing`,
  `max_society_standing`, `associated_with_org`, `associated_with_society` (what counts as
  association is in `world/societies/association.py`).

`catalog.leaf_catalog()` is the one palette behind both the Mission Studio leaf endpoint and
the admin predicate widget. `validation.validate_predicate_tree` rejects a malformed tree at
author time. `describe.describe_leaf` gives the player-facing reason for a match, and
`describe.explain_leaf_for_staff` names the hidden tier or tie for staff.

## Adding a leaf

Write `_resolve_*(ctx, **params) -> bool` and register it in `LEAF_RESOLVERS`. A parameter
with a fixed set of values also goes in `catalog.PARAM_ALLOWED_VALUES`.

# Relationships

Relationships are the ties between characters. A tie is two directed sides. Each side names the
other with labels, adds depth through play, claims a tier, and carries an Affection and a Conflict
gauge.

Code: `src/world/relationships/`, `frontend/src/relationships/` and
`frontend/src/components/character/RelationshipsSection.tsx`.

The folder guide,
[`src/world/relationships/CLAUDE.md`](../../src/world/relationships/CLAUDE.md), is the reference
for the model, the rules for faces, the models and services, who sees what, the web and telnet
surfaces, and the systems that read a tie. Terms are in the
[glossary](../../src/world/relationships/AGENT_GLOSSARY.md). This page holds how ties change on
their own, which the guide only names. [ADR-0308](../adr/0308-a-tie-is-two-sides-that-pool-one-depth.md)
records the shape.

## Bumps

A bump is a one-point nudge tied to one pose: up adds Affection, down adds Conflict.

- On telnet, `relationship plus <name>` or `relationship neg <name>` anchors to the newest pose by
  that face in the active scene that the character can see and has not bumped yet.
- On the web, a reaction emoji with a positive or negative value bumps the pose's author
  (`InteractionReactionViewSet`). The response says so (`bump_applied`). A neutral emoji does
  nothing to the tie.
- One bump per side and pose. That is the only limit.
- The other character is not told.

## Automatic affection shifts

A social action moves the **target's** side toward the actor. A successful Flirt adds a little
Affection and a successful Seduce much more. A negative amount (an offensive action, or a boon
that drains goodwill) adds Conflict. The amount is on the authored effect row
(`ConsequenceEffect.affection_amount`).

`apply_affection_shift` is the one path for these. It applies the character's relationship-gain
modifier to a gain, never to Conflict. A shift from an effect counts once per side, scene and
effect. A shift from a boon counts once per boon, so several boons stack.

## Social difficulty

Net Affection moves the difficulty of a social action against a character
(`resolved_difficulty_word`, `world/scenes/social_difficulty.py`). The bands are the
`depth_threshold` rungs of `RelationshipTier`: each band crossed is one step easier or harder, and
no affection is Normal.

A condition with `exploitable_tiers` also eases targeted scene actions against its bearer, social
or not. The largest such value counts; they do not stack. Other checks are unaffected.
The seeded Smitten condition has it, together with a defense penalty and extra damage from one
damage type.

## Conditions that gate modifiers

A `RelationshipCondition` names modifier targets (`gates_modifiers`). While a side holds such a
condition, the **other** character's total for that target counts in checks against the holder
(`relationship_gated_contributions`). Each condition counts once, so two conditions that gate the
same target count the modifier twice.

The seeded pair gates allure: **Attracted To** is permanent, and **Very Attracted** is temporary
and is cleared when the scene ends. A temporary condition also expires on its own; an hourly job
removes expired rows. A successful Flirt or Seduce sets both on the target's side.

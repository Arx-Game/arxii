# A magical sight is a condition that grants readings

ADR-5403-B: a character needs a way to read more of another character than the eye does (aura, scar detail, perks, true nature), cast like any other magic. A sight is an ordinary condition whose template turns on grants from a set fixed by code, so casting, duration, staff authoring and perception bonuses reuse what conditions already do; the cast stamps its success level on the instance, and one chosen look uses a cast sight up, while Primum sensing stays a check consequence effect (`REVEAL_PRIMUM`). We rejected a separate sight model with its own casting and expiry, and we rejected folding Primum sensing into the grants, because it senses a place at the moment of the cast and records what was found, and a grant is a state that a later look reads.

> Status: accepted · Source: issue #5403

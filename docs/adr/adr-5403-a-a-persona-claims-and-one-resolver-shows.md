# A persona claims details and one resolver shows them

ADR-5403-A: look, glance, the web sheet, telnet, the mask phrase and ambient lines all have to say what a character looks like, and a persona or kit disguise must be able to present an entirely different character without leaking the real one. A persona (`DetailsBox`, `PersonaTraitDescriptor`, `HiddenFeature`) stores only what it claims and hides, and one resolver (`world.forms.services.appearance`) lays the kit over the persona over the body for every reader, with a viewer's reveal as an input; on a persona that is not the primary one, a line nobody filled reads `???`. We rejected a composition per reader (the sheet had built its own trait list), because every reader would have to repeat the hiding rules and one omission shows the real value, and we rejected filling a blank persona line from the real character for the same reason.

> Status: accepted · Source: issue #5403

# ADR-6197: A government says how a title passes, and the game only suggests the heir

**Status:** Accepted (2027-01-01, #6197). Supersedes the succession choices in ADR-0098 and the
house claims in ADR-0313 and ADR-4983.

A `SuccessionLaw` row is a government: its name, its words, and one of three ways its titles
pass. By blood, the game names the heir from the family tree. By vote, it lists who can stand.
Only by story, it names nobody, because a title held by NPCs passes when a story makes it. The
heir is a suggestion on the staff page and seats nobody, since a disputed succession is the story
players come for. A claim belongs to a person in the family tree, as a ruler does, so a claimant
needs no character sheet. **Rejected:** one derivation per realm (five choices that differed only
in settings the row already had, with one named heir shared by every title under the law); a
default government on `Realm`, because a house already takes one from its template and a title
can have its own; seating the heir on a timer, which would settle disputes the owner wants played;
and a house as a claimant, because a claim is somebody's ambition.

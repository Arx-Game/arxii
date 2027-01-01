# ADR-6160: An outfit is itself while half of what was shown remains

Outfits had an acclaim number that did nothing, and nothing said when a changed outfit stopped being the one people had admired. On 2026-12-31 the owner ruled that acclaim belongs to the outfit and not to its pieces, that it is "the same outfit as long as it still has at least half of the old attire per viewing (and then, each time, it updates)", and that acclaim is never wiped: "if more than half, it probably forces a save as a new outfit, so someone could just go back to the old outfit."

An outfit remembers the pieces it had when it was last shown off (`OutfitShownPiece`). While at least half of them are kept it is the same outfit, and each showing starts the count again. An edit past half is saved as a new outfit with no acclaim, and the old one keeps its acclaim and goes back to the pieces it was shown with. Its acclaim counts only while it is worn. That means its owner last changed into it, and at least half of those pieces are on and in sight.

We rejected acclaim on each piece, because the owner wants the outfit remembered and a piece could then carry its renown into every outfit. We rejected wiping acclaim when an outfit changes too much, because the owner called it "probably unhealthy". We rejected working out which outfit is worn from the pieces alone, because two outfits may share all their pieces and still have different acclaim.

> Status: accepted · Source: issue #6160, part 2 of #6158, and the owner's rulings of 2026-12-31 · Verify against `is_same_outfit` and `split_off_new_outfit` in `src/world/items/services/outfit_acclaim.py`

# ADR-6158: Fine materials and gems are worth prestige, not stats

A finished piece kept no record of what it was made of, so a gown of rare silk and one of plain cloth were the same gown once made. ADR-0192 said a material reaches a piece only through its quality. That rule came from a spec an agent wrote, and the owner did not remember making it. On 2026-12-31 he ruled that "an item needs to know what it is made out of", that the benefit should be "pretty marginal as overwhelmingly all the stats are going to come from magic", and then that it should be "mostly prestige", with better odds for the crafter of a fine piece.

A piece now records its materials (`ItemMaterial`) when it is made. What its materials and adornments are worth counts toward the prestige of wearing it, at the same rate as the garment's own value. A card can raise that worth. A material's grade still helps the crafter's quality score, as ADR-0192 says, and no material gives a stat.

We rejected stats per material, because the owner wants power to come from magic and vows. We rejected working the materials out from the recipe, because a recipe may ask for any silk and only the craft knows which silk was used. We rejected multiplying the worth of materials by the quality tier, because quality already multiplies the garment's own value.

> Status: accepted · Source: issue #6158 and the owner's rulings of 2026-12-31 · Amends ADR-0192 (materials are potential) on prestige · Verify against `fine_materials_value` in `src/world/items/polish_services.py` and `_record_materials` in `src/world/items/crafting/services.py`

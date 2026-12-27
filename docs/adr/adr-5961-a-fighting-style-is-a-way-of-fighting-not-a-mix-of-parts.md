# ADR-5961: A fighting style is a way of fighting a player can picture, and every Tradition teaches the starting ones

The placeholder styles were numbered mixes of a defense, armor and weapons, each taught by one or two Traditions. On 2026-12-26 the owner ruled that styles describe "actually identifiable styles" and that not every mix gets one. So the game starts with eleven listed styles, small weapons are a gear kind apart from larger one-handed weapons, and every Tradition teaches every starting style through a tick on the style (`taught_by_all`). A tick was chosen over adding each Tradition to the style's list, because a Tradition written later would teach none until somebody remembered to add it. The same tick exists for vows (`works_with_all_vows`), but the starting styles list their vows instead, because a vow a style does not list gives nothing (ADR-5967).

Mitigation in light or no armor is a style of its own. A fighter in heavy plate and one in almost nothing are both meant to take huge hits, but the second does it with her vow and her techniques. We rejected giving that style row its own toughness: the owner ruled that the big boost comes from the covenant vow, so that a character without an active vow feels weak.

The default-rows button still deletes nothing. Removing the old styles has its own page, which moves their characters first and makes nothing itself.

> Status: accepted · Source: issue #5961 and the owner's rulings of 2026-12-26 · Verify against `FIGHTING_STYLES` in `src/world/seeds/default_rows/fighting_style_rows.py` and `replace_fighting_styles` in `src/world/seeds/fighting_styles.py`

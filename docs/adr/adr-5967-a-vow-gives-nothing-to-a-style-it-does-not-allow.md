# ADR-5967: A vow gives nothing to a character whose fighting style it does not allow, and its strengths start the day it is sworn

A vow is meant to be a very big deal, and the fighting styles it works with are where vows differ in kind. Before this, a vow's defense, offense and healing on the combat rows reached a character whose style did not list the vow, so the list hardly mattered. On 2026-12-27 the owner ruled that such a character gets "no bonuses at *all*", offense and healing included. We first planned to remove only the defense, or half of it, and he rejected both. The test sits in one place, the `covenant_roles` handler, so each reader of what a vow gives agrees without a check of its own.

He also ruled that a vow's strengths "should start immediately, though there'd be scaling perks as well". So the blend and the specialties read the vow thread as if it were at least at its first rung, and perks still grow with the thread.

Three edges are our reading and not his ruling. A character with no style keeps her vow, since there is no style for it to refuse. Armor her style does not list takes away the vow's defense and leaves its offense, which follows the older ruling that armor a style does not list gets her nothing. And because an unlisted vow now costs everything, the default rows tick every style for a vow they have no suggestion for.

> Status: accepted · Source: issue #5967 and the owner's rulings of 2026-12-27 · Verify against `vow_allows_style` in `src/world/covenants/style_fit.py`, `working_memberships` in `src/world/covenants/handlers.py` and `sworn_vow_width` in `src/world/magic/services/threads.py`

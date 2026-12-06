# ADR-5373-B: A GM's difficulty word is a rank gap from the story's level

A GM's six stored word keys (trivial, easy, normal, hard, daunting, harrowing) stay, and each now stands for one rank gap (`GM_WORD_RANK_GAPS`: 5, 3, 1, -1, -3, -5), measured from the running story beat's target level, or from the roller's own level when the scene runs no beat or the beat has none (`world/checks/gm_words.py`). The difficulty rolled against is the points of the level that sits that many ranks from the measuring level, held between 0 and the highest authored level, so each roller reads the word that is true for their own total. Previously each word was a fixed point total (`DIFFICULTY_VALUES`: 15 to 90), which meant the same for a level 3 and a level 20 character and stopped at rank 10. Ten other systems still use the old fixed totals as a bar (agriculture collection, currency, forms identification, locations, the missions report, tasking, and the worship intervention, invocation and sacrifice services, and the social difficulty helper); they are unchanged here and are left for a later decision.

**Rejected:** the fixed point total per word, for the reason above.

> Superseded in part by ADR-5405: a scene with no beat level is no longer measured from the roller's own level, the difficulty is no longer held between 0 and the highest authored level, and `DIFFICULTY_VALUES` is removed. The six words and their rank gaps stand.

> Status: accepted · Source: issue #5373 · verify against `src/world/checks/gm_words.py` (`gm_word_difficulty`) and `GM_WORD_RANK_GAPS` in `src/world/scenes/action_constants.py`

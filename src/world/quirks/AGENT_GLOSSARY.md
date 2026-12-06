# Quirks glossary

**Quirk**:
A Like or a Struggle a player writes about their own character, in their own words: a name and a description of any length, with no point value (#5381). A quirk never calls for a check of its own; the player says that a check they are already making is about it.
_Avoid_: trait, personality trait (the NPC `PersonalityTrait` is a staff catalogue), flaw, perk

**Like**:
The positive quirk (`QuirkKind.LIKE`): something the character enjoys doing and is invigorated by. It can overlap with resonance and is wider than magic.
_Avoid_: passion, interest, hobby

**Struggle**:
The negative quirk (`QuirkKind.STRUGGLE`, written "Struggle" for people and `struggle` in code): something that rattles the character or that they find hard to refuse, such as an upset, a temptation, a revulsion, an addiction or a hated group. The owner renamed it from "Hang-up" on 2026-12-05. The conditions system used the same word for a character fighting off a condition that has a hold on them. Since 2026-12-06 its word for people is Break Free (Break Free meter, Break Free roll, Break Free band, in the conditions glossary), so in any text a person reads "struggle" is this quirk and nothing else. The conditions code names still say `struggle` (`ConditionStruggleBand`, `struggle_situation`).
_Avoid_: Hang-up (the name before 2026-12-05), flaw, weakness, vice

**Entry names** (`EntryNames`, in `world/secrets/constants.py`):
What people read for one kind of entry: its name for one and for several ("Struggle", "Struggles"), with the forms a sentence needs worked out from those two. There is one row for the like, one for the struggle and one for the goal, and those three rows are the only place the server spells the names. `QuirkKind` and `EntryKind` take their labels from them, and a refusal, a lever reading, a help text or a telnet word that names a kind is put together from them (`QuirkKind.STRUGGLE.names`). The stored value of a kind (`struggle`) is code and does not follow the name. The web client's rows are `ENTRY_LABELS` in `frontend/src/quirks/labels.ts`.
_Avoid_: typing a kind's name in a string, label constants beside each use, a display name read off the stored value

**Entry**:
A like, a struggle or a goal, where the three share a rule: who can see it, whether it can be deleted, and the sheet's "known for" list (`EntryKind`, `VisibleEntry`). A goal lives in the goals package and a quirk here; "entry" names them together and is not a model.
_Avoid_: item, record (a record is the activity on an entry), personality entry

**Quirk status** (`QuirkStatus`):
Active, inactive or hidden. Only an active quirk can be named on a check or shown to another character. An inactive one is set aside and stays in the player's list; a hidden one is kept out of it. Either can be made active again, by this player or a later player of the character.
_Avoid_: archived, deleted, retired

**Record (of an entry)**:
The activity on an entry: every tagged check that names it, and every journal entry written about it (a goal's written progress, a like's or a struggle's entries). An entry with a record is never deleted (`entry_has_record`); it is made inactive or hidden. Its player reads the record and writes a note on each use, and staff read it too unless the use was on a very private interaction.
_Avoid_: history, log, usage

**Journal entry about a quirk** (`QuirkJournalLink`):
A journal entry a player wrote about one of their character's likes or struggles, as they write one about a goal. It is a goal journal entry (`GoalJournal`) that names no goal, plus a link row here that names the quirk: one journal, one weekly XP cap shared with goal entries, no reverie. A quirk with one is never deleted (ADR-5381-K).
_Avoid_: quirk journal (there is no second journal), like log

**Check context** (`CheckContext`):
What a player adds to one roll they are already making: the goal it is about, the like or struggle it is about, and whether to spend a reverie on it. It is opened before the roll (`open_check_context`) and settled after it (`settle_check_context`). Effort and a thread pull are not part of it. On the page it is the Context menu of a roll's set-up.
_Avoid_: roll options, check modifiers, tag set, boost

**Tagged check** (`TaggedCheck`):
One roll, or one interaction with no roll, that its player said is about a goal, a like or a struggle, stored as one row. It points at the stored roll and the interaction, holds the roll's final result tier, the goal bonus drawn, whether a reverie was spent, and the player's note. "Tagged" is the code's and the docs' word; the player's word is that the roll "is about" the entry. Nothing is stored for a roll in an ephemeral scene.
_Avoid_: goal application (the removed `GoalApplication`), invoked goal, goal check (a goal never calls for a check of its own), aspect

**Tag**:
The link from one roll or one interaction to the goal or the quirk it is about. A tag costs nothing to make. Only its own player and staff are shown it, even when the entry is public.
_Avoid_: label, mark (a mark is a resonance mark on an act, #5327), flag

**Crashout**:
What a failed tagged check costs the character (`run_crashout`, rulings 25 and 26): a flat amount of fatigue in the social pool for a social check and the mental pool for any other, a few points of Dismay, and each condition a card the character holds names for a crashout. It happens on a final result of Failure or worse, never on a Partial Success, and once for one stored action. The player alone is told one line, which gives no reason. "Crashout" is the owner's word and is never shown to a player.
_Avoid_: backlash, penalty, fumble, botch (a botch is a Critical Failure tier), meltdown

**Dismay**:
The condition a crashout builds. It is counted in points and has three levels, which the owner named Alas, Alack and Woe. It is a condition staff author, and `QuirkConfig.dismay_condition` is the link that tells a crashout which condition it is. While it is on a character she regains less mental fatigue. No code names Dismay or its levels.
_Avoid_: despair, stress, a "Dismay penalty" (the cut to recovery is a row staff author on each level), calling a level a tier (a tier is a check's result)

**Crashout condition** (`DistinctionCrashoutCondition`, in `world/distinctions/`):
One row on a card: a condition a crashout builds on the card's holder, its amount, and whether the failed roll must have been about a goal. Anger Issues and Vainglorious use it on any crashout; Hubris uses it for its 10 more Dismay on a failed goal check.
_Avoid_: card condition (a condition a card gives, `Distinction.granted_condition`, is a different thing: its holder has it all the time), crashout effect, trigger

**Social check**:
A check whose check type sits in a category staff have marked social (`CheckCategory.is_social`, call 96). A crashout on one lands in the social fatigue pool. It is a setting on the category, never a guess from the category's name or from an action's category.
_Avoid_: social action (an action's `ActionCategory` is a different thing), social roll

**Known for**:
The sheet's list of the likes, struggles and goals a viewer who is neither the character's player nor staff may read: the well known ones, and the rumors that viewer's own character has learned (`known_for`).
_Avoid_: public quirks, reputation (that is societies' standing), traits

**Reverie**:
A small currency a character earns from likes, struggles and goals and spends to lift the result of one roll one tier (#5381 rulings 33 to 41). A character holds up to 7 (`reverie_limit`), a new character holds none, and a reverie is spent before the roll, in the step where the roll is set up. The count is `ReveriePool.held`; `earn_reverie` and `spend_reverie` are its only writers.
_Avoid_: inspiration, luck point, reroll, hero point, kudos (that is an account's, never a character's)

**Reverie source**:
One of the three things that pay a reverie, each at most once in a game week before any card: a like (the first roll tagged with a like that succeeds), a struggle (the same for a struggle) and a goal (the first written progress on a goal). Stored as `ReverieEarning.source`, an `EntryKind`. The week's total is only ever the sum of the three sources. A source whose earning is refused because the character holds their limit is not used up.
_Avoid_: reverie type, weekly reverie cap (there is no total cap, only each source's count)

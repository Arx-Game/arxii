# Quirks glossary

**Quirk**:
A Like or a Hang-up a player writes about their own character, in their own words: a name and a description of any length, with no point value (#5381). A quirk never calls for a check of its own; the player says that a check they are already making is about it.
_Avoid_: trait, personality trait (the NPC `PersonalityTrait` is a staff catalogue), flaw, perk

**Like**:
The positive quirk (`QuirkKind.LIKE`): something the character enjoys doing and is invigorated by. It can overlap with resonance and is wider than magic.
_Avoid_: passion, interest, hobby

**Hang-up**:
The negative quirk (`QuirkKind.HANG_UP`, written "Hang-up" for people and `hang_up` in code): something that rattles the character or that they find hard to refuse, such as an upset, a temptation, a revulsion, an addiction or a hated group.
_Avoid_: struggle (#5357 owns that word for breaking free of a condition), flaw, weakness, vice

**Entry**:
A like, a hang-up or a goal, where the three share a rule: who can see it, whether it can be deleted, and the sheet's "known for" list (`EntryKind`, `VisibleEntry`). A goal lives in the goals package and a quirk here; "entry" names them together and is not a model.
_Avoid_: item, record (a record is the activity on an entry), personality entry

**Quirk status** (`QuirkStatus`):
Active, inactive or hidden. Only an active quirk can be named on a check or shown to another character. An inactive one is set aside and stays in the player's list; a hidden one is kept out of it. Either can be made active again, by this player or a later player of the character.
_Avoid_: archived, deleted, retired

**Record (of an entry)**:
The activity on an entry: for a goal, its written progress and its draws on a check; for a quirk, the checks tagged with it, which arrive with the check context (#5381 step 3). An entry with a record is never deleted (`entry_has_record`); it is made inactive or hidden.
_Avoid_: history, log, usage

**Known for**:
The sheet's list of the likes, hang-ups and goals a viewer who is neither the character's player nor staff may read: the well known ones, and the rumors that viewer's own character has learned (`known_for`).
_Avoid_: public quirks, reputation (that is societies' standing), traits

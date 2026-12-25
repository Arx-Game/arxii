# Vote of `facts`

I checked the statements of the five drafts against the code on `main` at commit `f0e175ef`. The code decides here, not the documents in `docs/`. I read the drafts in the order a, e, c, b, d. All five branches were there.

I read the code and did not run the game. I opened the README of draft A while I was checking and before I had written my scores. The other four stayed closed.

Paths below start at the root of the repository.

## Scores

| Draft | System | Easy to understand | Makes me want to play | Reason |
|---|---|---|---|---|
| a | magic | 7 | 7 | It covers the most, and nearly all of it is true, but it is long. |
| a | combat | 7 | 7 | It has the widest list of entries, with two typed habits that go wrong. |
| a | progression | 8 | 7 | Clear steps, and I found only small faults. |
| e | magic | 8 | 6 | It is short and easy, but it says in several places that Primal magic corrupts. |
| e | combat | 8 | 6 | The duel is a good first fight, but combos and waking are wrong. |
| e | progression | 8 | 5 | Mostly true and very dry, and one typed line fails. |
| c | magic | 8 | 8 | Short examples explain the hard words, and two typed lines fail. |
| c | combat | 8 | 8 | It explains when an action makes you ready, which most drafts leave out. |
| c | progression | 8 | 7 | True in small details, but it leaves out stat points. |
| b | magic | 8 | 9 | One character carries every idea, and the hard rules are right. |
| b | combat | 8 | 8 | The only draft that is right about both a Rally with a strike and waking in a fight. |
| b | progression | 8 | 8 | It is exact about when the next Path can be chosen. |
| d | magic | 7 | 8 | It has a strong opening, but several names of buttons and panels do not exist. |
| d | combat | 7 | 8 | It is exciting, but it is wrong about which fights can kill you. |
| d | progression | 7 | 7 | It is the only draft that says where a skill stops, and that number is right. |

## Where I got lost

**Draft a**

- "On telnet, type your action and then combat ready." I thought this was true for every action. After a Guard it takes your readiness back.
- "A roll decides how much of the burn works, and you only lose the points that work." I first thought that the points which work are lost to me. It means that you pay only for the part that takes effect.
- "The choice does nothing until a short rite called settling." I looked for what the rite needs, and the entry does not say it.

**Draft e**

- "You can suggest which one. Use Reaching for and leave the deed as Nothing." I thought "Nothing" meant that I should not touch the row. It is the name of a choice.
- "With those two, running short of anima and mishaps make it worse." I had to go back to find which two. One of the two is wrong as well.
- "It takes two different players, or one player and a character run by a GM, who is a person that runs stories." There are three people in one sentence, and I lost count.

**Draft c**

- "First, you pull a thread. Your character has threads, which are bonds to the people and things that matter to them. Then you burn resonance." I thought that pulling and burning were always done together.
- "Typing it a second time takes it back, so check with combat if you are not sure." I had to look for what "it" was. It is `combat ready`, and the warning is right and useful.
- "Both cost resonance." I had to go back to see which two things it meant.

**Draft b**

- "They can rally a friend in the same round as most casts, but not in the same round as a strike." I read it twice because it sounded odd. The code says the same.
- "In a fight where nobody can die, going past the margin only costs the resonance." I thought this was about duels. It is about the risk level of the fight.
- "On telnet, your action is set as soon as you type it. You can still type a different one instead." I was not sure if the first action was lost. It is replaced.

**Draft d**

- "A cast alone is often too weak for a hard moment. To make it stronger, you pull a thread and burn resonance along with it." I thought that a pull always needs a burn.
- "You can pull it with any cast." I took this to mean every technique I know. It is only the techniques of that Gift.
- "To see the words, type `feel` and a made-up word." I read it twice because it sounds like a joke. It is the right way to get the list.

## What I would keep

**Draft a**

- "If your character reads the enemy badly, they will be sure of a wrong answer, and the game does not tell you. You get only one try for each enemy in a fight."
- "Do it soon. Until you have decided, you cannot spend XP on that character. A cosmetic scar has no drawbacks and does not hold you up."

**Draft e**

- "This does not apply when another player's character hurt you." It is about anima that blocks a blow. No other draft has this rule, and it is true (`src/world/vitals/health.py:62`).
- "A scene that is not saved pays nothing." This is also true, and only this draft says it (`src/world/magic/services/marking.py`, the message `_EPHEMERAL`).

**Draft c**

- "Say Ysolde guards a door. If she is terrified and stays, that is Primal. If the child behind the door thanks her, that is Celestial. If she enjoys hurting the man who tried to get in, that is Abyssal."
- "Guarding is your main action, and it makes you ready, so do not type combat ready after it."

**Draft b**

- "You can rally and still cast in the same round, unless the technique is one that charms or persuades people. You cannot rally and strike, flee, or taunt in the same round."
- "Tessaly drives off a thief. You write that she checks her brother for burns, and you choose loyalty."

**Draft d**

- "Skills stop just before each new ten. A skill at 19 stays there, however much your character practices, until you pay XP. Then it goes to 20 and can grow again."
- "Choose what is true for your character. If Maren frightened a guard and enjoyed it, that is one resonance. If she did it out of fear for Tobin, that is another."

## My vote

- Magic: **b**
- Combat: **b**
- Progression: **b**
- Best overall: **b**

The full order is b, c, a, e, d.

Draft b is first because I found the fewest wrong statements in it, and because it is right where the rules are hardest. Its typed lines match the command classes. Its button names are nearly all the real ones.

Draft d is last because of one sentence that can cost a player their character: it says that only a lethal fight can kill. It also names screens that do not exist, and it teaches a round that the game does not allow, a Rally with a strike.

Draft e is just before it. A short text that says Primal magic corrupts would keep new players away from the safest thing they have.

## What the winner still lacks

- From a, `### Standoff`, `### Fighting style`, `### Mark a foe`, and `### Thread perk`. Draft b has no entry for them.
- From d, `### Wall`. Draft b does not tell the reader how a boss is broken.
- From d, `### Breakthrough`, the sentence with 19 and 20.
- From c, `### Break Free`.
- From c, `### Learning techniques`, the sentence about the Golden Hare. It is the price at the Academy.
- From c, `### Breakthrough`, the advice to stop training a skill while it is stuck.
- From e, `### Health`, the sentence about anima and other players.
- From e, `### Marking an act`, the sentence about a scene that is not saved.
- From a, `### Consider`, the way to do it on the web page. Draft b says it is a telnet command only.

## What is wrong

The marks in the first column mean:

- **rule**: the game does something else.
- **screen**: the button, panel, or label has another name, or is not there.
- **command**: the typed line does not do what the draft says.
- **part**: true in most cases, but not in all that the sentence covers.

### Draft a

| Mark | The sentence | What the game really does | Where |
|---|---|---|---|
| command | "On telnet, type your action and then combat ready." | `combat ready` is a switch. Guard, Cover, Flee, Succor, Taunt, Demoralize, and Parley make you ready at once, so typing it after them makes you not ready. | `src/actions/definitions/combat_maneuvers.py:840`, `src/world/combat/services/declarations/interpose_declaration.py:114` |
| command | "On telnet, add effort=high to the end of the line." | This works for a cast. A Strike is always declared at medium effort. | `src/world/combat/services/declarations/strike.py:292` |
| part | "You can do it beside your main action, so you still get to fight." | A Rally goes beside a cast that is not social. Declaring a Strike drops the Rally, and a Rally replaces a Strike. | `src/world/combat/services/declarations/strike.py:297`, `src/world/combat/services/declarations/rally.py:41` |
| command | "On telnet, type wake to try to get up." | If a blow in a fight knocked your character out, `wake` is refused until the fight's round ends. The game rolls for you then. | `src/world/vitals/services.py:2217` |
| command | "On telnet, type aura to see where your character stands, and aura settle to perform it." | The rite needs one item as an offering, so you type `aura settle <item>`. With no item it is refused. | `src/commands/drift_correction.py`, `src/world/magic/services/drift_correction.py:281` |
| part | "After this, look for somebody your character cares about, and learn to weave a thread to them." | The lesson is not enough. The relationship must also have reached a set depth. | `src/world/magic/services/threads.py:950` |
| part | "Your character needs a mentor for those, because nobody can learn them from a book." | This is the rule, but something on a character can let them teach themselves. | `src/world/magic/services/tradition_teaching.py:15` |
| part | "Some places are full of Primum, and so are some creatures. Your character can take it out and use it to make magical items." | You can take it only from a lair or a slain creature. An ordinary room, such as a forge, gives none. | `src/world/magic/services/harvest.py:3` |

### Draft e

| Mark | The sentence | What the game really does | Where |
|---|---|---|---|
| rule | "Primal can corrupt you, and Abyssal does so the most." | A normal Primal cast adds no corruption. Its number is 0, the same as Celestial. Only Abyssal has a number above 0. | `src/world/seeds/game_content/magic.py:1698` |
| rule | "Primal casting adds some." | The same mistake, in the entry Corruption. | the same line |
| rule | "Corruption builds mostly from Primal and Abyssal casting, and too much locks your character down." | The same mistake, in the mouse-over text that most readers will see. | the same line |
| rule | "With Primal or Abyssal resonance it can add corruption." | The same mistake, in the entry Mishap. A mishap multiplies corruption, and zero stays zero. | `src/world/magic/services/corruption.py:198` |
| command | "To start as the Sinner, type tether burden <partner>. To start as the Sineater, type tether bear <partner>." | Both lines also need `resonance=<resonance>`. Without it the game refuses the line. | `src/actions/definitions/soul_tether.py:111` |
| command | "Type feel alone to see the words." | `feel` alone shows what your character feels now. A new character reads "No feeling declared." | `src/actions/definitions/mood.py:108` |
| command | "On telnet, type goal to see yours, and goal add title=<title> description=<text> to set one." | A new goal also needs `points=<number>`. | `src/actions/definitions/goals.py:348` |
| command | "Then perform the rite. On telnet, type aura settle." | You must name an item as the offering. | `src/world/magic/services/drift_correction.py:281` |
| rule | "Each needed action has to come from someone in the fight, and you have to know the combo." | It is enough that one person in the fight knows it. Some unknown combos can also be found when all the parts are there. | `src/world/combat/services/combos/combo_detection.py:141` |
| command | "You can type wake to try once each round, and you will succeed in the end." | When a blow in a fight knocked you out, typing `wake` is refused. The game makes the roll at the end of each round. | `src/world/vitals/services.py:2217` |
| rule | "Your basic stats and your languages do not rust." | Languages do not. The weekly rust leaves out languages only, and statistics earn development too. | `src/world/progression/services/skill_development.py:322` |
| part | "Marking tires you, and it pays less the more you mark in one week." | An Abyssal mark tires the person it was taken from and not you. | `src/world/magic/services/gain_fatigue.py:46` |
| part | "Only some Gifts care about Primum." | Every major Gift is meant to have a substance, and every character has a major Gift. Minor Gifts have none. | `src/world/magic/models/gifts.py:157` |
| part | "On telnet, type combat ready after your action." | Not after a Guard, a Flee, or a Taunt, which make you ready by themselves. | `src/world/combat/services/declarations/interpose_declaration.py:114` |

### Draft c

| Mark | The sentence | What the game really does | Where |
|---|---|---|---|
| command | "On telnet, type tether burden <partner> if you will be the Sinner, or tether bear <partner> if you will be the Sineater." | Both lines need `resonance=<resonance>` as well. | `src/actions/definitions/soul_tether.py:111` |
| command | "On telnet, type feel to see the words, then feel <word> because <reason>." | `feel` alone shows only what your character feels now. The list of words comes when you type a word that the game does not know. | `src/actions/definitions/mood.py:108`, `src/actions/definitions/mood.py:48` |
| part | "Your character can cast with too little anima, but it hurts them." | The cast takes your anima to zero and takes no health. The harm comes later, as Soulfray. | `src/world/magic/services/anima.py:34` |
| part | "You can still take your main action." (Rally) | Not a Strike and not a Guard. They take the whole round. | `src/world/combat/services/declarations/strike.py:297` |
| screen | "On the web, start it from the Rituals page." | The page is there, at `/rituals`, but the top menu has no link to it. The draft should give the address. | `frontend/src/App.tsx:1273`, `frontend/src/components/Header.tsx:248` |
| part | "You make yours after you enter the game. Open Magic on your character sheet and press Create anima ritual." | True only if nobody in the game teaches it. If somebody does, the button is not there. The next sentence of the draft half says so. | `frontend/src/magic/components/FirstAnimaRitual.tsx` |

### Draft b

| Mark | The sentence | What the game really does | Where |
|---|---|---|---|
| part | "Primal and Celestial magic do not." (corrupt) | True for a normal cast. A character whose aura is mostly Abyssal is corrupted when they burn Primal or Celestial resonance. | `src/world/magic/services/corruption.py:219` |
| screen | "On the web, click somebody's name in the scene and choose Challenge." | The menu row is called "Challenge to a duel". | `src/actions/persona_menu.py:204` |
| part | "This is a telnet command." (Consider) | On the web page you can study a person for Threat, which gives the same reading of an enemy in the fight. | `src/actions/definitions/study.py`, `frontend/src/scenes/components/PersonaMenu.tsx:731` |
| part | "In a fight where nobody can die, going past the margin only costs the resonance." | This holds in every fight whose risk level is not lethal. An enemy's blow can still kill in some of those fights. | `src/world/combat/models.py:325`, `src/world/combat/services/techniques/technique_resolution.py:158` |
| part | "It leaves out Paths they are not ready for, so ask a game master early what each one needs." | True for the Durance card. The Progression page in the Characters menu shows all the next Paths early. Draft b names that page in its magic file. | `src/world/progression/selectors.py:42`, `frontend/src/magic/components/PathIntentCard.tsx` |
| part | "On the web, press Reaching for under your pose, choose the resonance, and choose the act under Pointing at." | The row is inside the menu called Context, which the draft does not name. | `frontend/src/game/components/CommandInput.tsx:1728` |

### Draft d

| Mark | The sentence | What the game really does | Where |
|---|---|---|---|
| rule | "Only a lethal fight can kill your character." | A blow from an enemy that takes health below zero can start the dying at any risk level. What protects you is that the attacker is another player's character. | `src/world/vitals/peril_resolution.py:228`, `src/world/vitals/services.py` (`process_damage_consequences`) |
| rule | "When a character's health is gone in a lethal fight, they may start bleeding out." | The same mistake, in the entry Healing. | the same lines |
| rule | "A rally uses your social action, so you can still strike or cast a physical technique." | You can cast. You cannot strike, because a Strike drops the Rally. | `src/world/combat/services/declarations/strike.py:297` |
| rule | "You can pull it with any cast." (the Gift thread) | Only with a technique that belongs to that Gift. | `src/world/magic/services/resonance.py:998` |
| screen | "The panel "Your resonances" shows which are kindled and why." | The panel is called "Resonances". | `frontend/src/magic/components/KindledResonancesPanel.tsx:123` |
| screen | "If you left it for later, open Magic on your character sheet and press Finish your Glimpse." | The button says "Finish the Glimpse". | `frontend/src/magic/components/SpellbookTab.tsx:520` |
| screen | "On the web, open Magic on your sheet and press Settle your aura." | The button says "Settle the aura". | `frontend/src/magic/components/AuraReflections.tsx:65` |
| screen | "On the web, look for "Give in to your" and the name of the resonance when you choose your cast." | It says "Give in", and then "Give in to" and the name. There is no "your". | `frontend/src/combat/components/FuryDeclaration.tsx` |
| screen | "On the web, press Pull Threads, pick a thread and a tier from 1 to 3, and then set under Strain how much resonance to burn." | In a fight the field is called "Burn resonance". "Strain" stands above it only when you cast outside a fight. | `frontend/src/magic/components/threads/PullBurnInput.tsx:118`, `frontend/src/scenes/components/ActionPanel.tsx:1260` |
| command | "On telnet, type "tether burden NAME" if you are the Sinner or "tether bear NAME" if you are the Sineater." | Both lines need `resonance=RESONANCE` as well. | `src/actions/definitions/soul_tether.py:111` |
| part | "A magic skill needs a mentor whose Tradition teaches it." | Something on a character can let them teach themselves. | `src/world/magic/services/tradition_teaching.py:15` |
| part | "You can say early which one you want. On the web, open Growth and pick it on the Durance card." | The Durance card lists Paths only when your next level begins a new stage. To choose earlier on the web, use Progression in the Characters menu. The telnet line works early. | `src/world/progression/selectors.py:55` |

### Commands that match

I read the command classes for these, and the lines in the drafts fit them: `cast` with `pull=`, `tier=`, `burn=`, `givein=`, `variant=` and `wound=`; `strike`, `clash`, `combat` and its words; `acts`, `pose/reach`, `pose/reflect`, `pose/entreat`, `pose/sineat`, `endorse`, `threads`, `thread imbue`, `thread weave`, `ritual`, `conjure`, `extract`, `scar`, `entry flourish`, `learn`, `train skill`, `train technique`, `durance`, `progression`, `journal`, `rscene`, `nominate`, `kudos claim`, `react kudos`, `deed spread`, `standoff`, `consider`, `position`, `sphinx`, `breakfree`, `duel`, `covenant engage`, `sheet/magic`, and `sheet/status`.

One of them is right but hard to use. `nominate pose=<number>` wants the number that the game stores for the pose. The numbers that `endorse poses <name>` prints are positions in the scene and are not the same. I found no typed list that shows the right one. Drafts a, d, and e give the line with no warning. Draft d adds that it is easier on the web, and drafts b and c send the reader to `help nominate`.

### Numbers

The drafts hold few numbers. All of these are in the code: level 3 for the next Path (`src/world/classes/services.py:21`), a skill that stops at 19 (`src/world/skills/services.py:61`), a pull with a tier from 1 to 3, one try to dig deep in a round, one new name on the random scene list in a week (`src/world/progression/services/random_scene.py:373`), and one stat point for each level after the first (`src/world/progression/services/stat_points.py:36`). I found no number that the code does not hold.

### Promises that staff content must first fulfil

The code is there for all of these, but it does nothing, or it refuses, until staff have written the rows. The drafts speak as if they were ready. I cannot see the live database, so somebody has to check each one there.

| Promise | Drafts | What must exist | Where |
|---|---|---|---|
| You can buy the unlock for the third level and later ones. | all | A class unlock for each level. The code itself makes only the one for level 2. | `src/world/progression/seeds.py:237` |
| You can buy a breakthrough for a stuck skill. | all | A row for each skill at each stop. Without it the game says "contact staff". | `src/world/skills/services.py:747` |
| Your anima blocks a deadly blow. | all | Rows that say how much each result blocks. With none, there is no roll. | `src/world/magic/services/anima_block.py` |
| You can settle your aura. | all | The rite must be set up. Until then `aura` says that it is not. | `src/commands/drift_correction.py` |
| You can form a Soul Tether. | all | The ritual must exist. | `src/actions/definitions/soul_tether.py` |
| You can dig deep. | all | The settings for the roll. Without them the game says "There is nothing to dig deep with yet." | `src/world/combat/dig_deep.py` |
| Power rises as the rounds go by. | a, b, d | A growth curve for the fight. | `src/world/combat/escalation.py` |
| A clash can start. | all | A table of results on the technique. Without it the clash is skipped. | `src/world/combat/clash.py:1284` |
| You can take Primum out of a lair or a creature. | all | The roll, the skill, and the item must be set, and a place or creature must hold some. | `src/world/magic/services/harvest.py` |
| There are combos, thread perks, and advanced Paths. | all | They are rows that staff write. | the matching models |

### What I could not check

- How many combos, perks, Paths, fighting styles, and teachers there are in the live game.
- Whether players get enough action points in a week to follow the advice in the guides. The amounts can be changed by staff.
- "A technique alone is modest" and "you can win a fight that you would lose with a sword alone". This is balance, and it needs a real fight.
- "Later levels ask for Legend." The requirement exists in the code, but the levels that use it are written by staff.
- Draft b: "Accepting an offer is done on telnet." I found web code for accepting lessons in weaving, and I did not follow every way to accept a technique.
- Draft c: "Friends make this easier." (Break Free) I saw that a Rally acts on such a hold, and I did not measure how much.
- Draft e: "If your character does die, you can still watch and pose in a limited way until you retire them." The code has such a time and a retire step. I did not check what the page shows.
- How each screen looks. I read the labels in the source and did not open the pages.

# A plan for the magic tutorial

This is a plan. Nothing in it is built. It answers part of issue #5356.

Everything marked PLACEHOLDER is a stand in for words the owner will write.

I checked the code on `claude/audit-repairs-three` at commit `5c5715168`. File and line numbers are from that commit. `docs/systems/missions.md` does not exist there, so I read `docs/roadmap/missions.md` and the code.

## Three shapes, and the one I took

**A. The teacher who asks for something.** A teacher has lost their own magic and asks the character to light the lamps one last time.

**B. The shut room.** A younger student has worked magic for the first time. She is frightened, and her magic has shut the door. Only magic will open it. The character goes in. The student asks about the character's magic, and each answer is something the player does.

**C. A night with another new player.** Two newcomers must keep watch together, and each has to help the other's magic.

| | A. The teacher | B. The shut room | C. The night watch |
|---|---|---|---|
| Would a newcomer go on | Perhaps. It feels like a lesson. | Yes. Somebody needs help now. | Yes, if the other player is good company. |
| Do they do things | Some. A teacher tends to talk. | Yes. Every question is answered by doing. | Yes, but they may wait a long time for each other. |
| Does it end with what is theirs | Partly. They do what the teacher wants. | Yes. She asks about their magic and nobody else's. | Partly. The other player shares the ending. |
| Can staff write it today | Yes | Yes, with small gaps | No. Nothing pairs two new players. |

I took B. In A the player is taught. In B the player is the one who knows, because the student knows even less. That makes a newcomer look at their own character. It also works alone at any hour, which C does not.

## 1. The idea

1. A teacher at the Academy stops the character at a shut door, because a younger student is behind it and her new magic will not let anybody out.
2. The character goes in, the door shuts, and she asks what it feels like, what theirs can do, and what they will do with it.
3. The player answers by doing: they name the feeling that gives them strength, cast their first technique, say what they feel, and pull the thread to their own Gift.
4. That last cast opens the door, and it is stronger than the first one because of a feeling and a thread that belong to this character.
5. A bad roll never ends it, nobody can be hurt, and a player who leaves can come back.

## 2. The steps

A whole run should take ten to fifteen minutes. All times are my guesses. No new player has tried this.

### Step 1. The teacher at the door

* **Where:** the Academy, where the first mission of a Beginning ends.
* **The player does:** on the web, presses Talk beside the teacher in the room panel, and then presses the offer. On telnet, types `hire <teacher>` and then `hire offer <number>`.
* **The game does:** gives the mission. It appears under Stories on the web and under `mission` on telnet.
* **Words:** PLACEHOLDER A student is behind this door and we cannot reach her.
* **Understood afterwards:** people in the world ask for things, and Stories is where to find them.
* **Time:** one minute.
* **If the check fails:** there is no check.
* **If the player goes away:** the offer is still there.

### Step 2. Go in

* **Where:** still at the door.
* **The player does:** opens Stories, opens the mission, and presses the one choice. On telnet, types `mission beat <number>` and then `mission resolve <number> option=1`.
* **The game does:** makes a room for this character alone and moves them into it.
* **Words:** PLACEHOLDER The door shuts behind you.
* **Understood afterwards:** a choice in a story really moves the character.
* **Time:** one minute.
* **If the check fails:** there is no check.
* **If the player goes away:** they come back to the same room. The room lasts until the mission ends.

### Step 3. What does it feel like

* **Where:** the shut room, until the end.
* **The player does:** presses the answer. The game reads which feeling the player chose when they made the character, and the card names it.
* **The game does:** rolls an easy check and pays the first points of that resonance at once. A new character has none.
* **Words:** PLACEHOLDER She asks what you feel when it comes.
* **Understood afterwards:** my magic runs on this feeling, and now I have some of it to spend.
* **Time:** one minute.
* **If the check fails:** she did not understand, and the same choice is there again. It costs nothing. A partial success is enough to go on.
* **If the player goes away:** the points stay.

### Step 4. Show me

* **The player does:** presses Start Scene in the room panel. Then they press the round button with crossed swords, open Cast, choose a technique, and press the button that says Cast and its name. On telnet, `scene start`, then `cast`, then `cast <technique>`.
* **The game does:** rolls with the statistic and skill of the character's own Path. It shows the cast with the name the player gave the technique. The mission goes on by itself.
* **Words:** PLACEHOLDER She asks you to show her what yours can do.
* **Understood afterwards:** this is how I cast, and this is my technique.
* **Time:** three minutes. It is the longest step, because everything on the screen is new.
* **If the check fails:** the mission still goes on. The student has seen magic go wrong for somebody else, and that calms her too.
* **If the player goes away:** the step waits. The scene ends when the last person leaves, so they press Start Scene again.

### Step 5. Say what you feel

* **The player does:** opens Context under the pose, presses Feeling, chooses a word, writes why, and sends a pose. On telnet, `feel <word> because <reason>`.
* **The game does:** the feeling wakes the resonance, and the game calls it kindled. The Resonances panel shows it with the player's own reason. A new choice appears in the mission, and the player presses it.
* **Words:** PLACEHOLDER Her magic pushes back, so let yourself feel yours.
* **Understood afterwards:** when my character feels something, their magic gets stronger.
* **Time:** three minutes.
* **If the check fails:** there is no check. A word that belongs to another feeling does not open the choice. On the web, the page says beside the word what it kindles. A second choice, to go on without it, is always there.
* **If the player goes away:** the feeling ends with the scene. They start the scene and say it again.

### Step 6. Hold on to it

* **The player does:** opens Cast, chooses a technique of their Gift, presses 1 beside the thread named for that Gift, and casts. On telnet, `cast <technique> pull=<gift> tier=1`.
* **The game does:** takes one point of resonance and one point of anima, which is magical energy. It shows the bonus before the cast. Then the door opens.
* **Words:** PLACEHOLDER The door is held shut by her magic, so use all of yours.
* **Understood afterwards:** the thread ties me to my own Gift, and it is there every time.
* **Time:** two minutes.
* **If the check fails:** the door opens anyway. The words say that it took everything they had.
* **If the player goes away:** they start the scene and say the feeling again. The mission does not go back, so the feeling is only needed for the stronger cast.

### Step 7. What will you do with it

* **The player does:** presses one choice. Each Path has its own answer, and the player sees only the one for their Path.
* **The game does:** ends the mission, moves the character back to the Academy, and shows the closing words.
* **Words:** PLACEHOLDER She asks what you will do with yours.
* **Understood afterwards:** my Path is how I use my Gift.
* **Time:** one minute.
* **If the check fails:** there is no check.
* **If the player goes away:** the choice waits.

### Step 8. Tell the teacher

* **The player does:** reports to the teacher. On telnet, `mission report <number> style=accurate`. The web has a button for it.
* **The game does:** closes the mission and pays the coin, if staff add any.
* **Words:** PLACEHOLDER The teacher thanks you by name.
* **Understood afterwards:** the Academy knows me now, and I can go to people here.
* **Time:** one minute.
* **If the player goes away:** the report waits.

A player who gives up types `mission abandon <number>` or uses the journal on the web. They are put back at the door and can take the offer again at once.

### What the player has at the end

| Promised | Where it comes from |
|---|---|
| Their own Gift | They cast one of its techniques in steps 4 and 6, and the thread they pull carries its name. |
| Their Path | It decides the roll in every cast. Step 7 names it. |
| A kindled resonance | Step 5, with a reason they wrote. |
| A thread | Every new character already has one to their Gift. Step 6 is the first time they use it. |
| A first cast that is theirs | Step 4 has no set technique. |

They do not weave a new thread. That needs a teacher and experience points, so it cannot be a first lesson.

## 3. What does each step today

"Tried" means I did it on a running server with made up rows.

| Step | What does it | In the code | State |
|---|---|---|---|
| 1. The offer | An NPC offer of kind Mission, with details that name the mission | `src/world/npc_services/models.py:524` and `:756` | Works. Tried on both. |
| 1. Only after the first mission | Predicate `has_completed_mission` in the mission's availability rule | `src/world/predicates/predicates.py:384`, read at `src/world/missions/services/visibility.py:39` | Works. I tried the "not twice" half. A test in the repository covers the other half. |
| 2. The room | Entry node, option of kind Branch, with Spawns instance ticked | `src/world/missions/models.py:731`, `src/world/missions/services/resolution.py:596` | Works. Tried on telnet. |
| 2 to 7. Only in that room | Node with Location mode Spawned Instance | `src/world/missions/services/resolution.py:237` | Works. Tried. |
| 3. The answer | Option of kind Check with a theme. One theme can serve every Primal feeling, and each character is paid only their own. | `src/world/magic/services/kindling.py:694` and `:1554` | Works. Tried on telnet with one option for each feeling. Tried the shared option through the same service, without a client. |
| 3. Again after a failure | The Failure routes lead back to the same node | `src/world/missions/models.py:1098` and the target above it | Works. Tried. |
| 4. The scene | The Start Scene button | `src/actions/definitions/scenes.py:40`, `frontend/src/game/components/room-panel/RoomHeader.tsx:126` | Works, but no mission can start one. MISSING, see 4.6. |
| 4. The cast | Option of kind External act, act Technique Cast | `src/world/missions/constants.py:178`, reported at `src/world/magic/services/techniques.py:2655` | Works, also when the roll fails. Tried on telnet. |
| 4. A technique that harms everybody in a room | Nothing | refused at `src/world/scenes/cast_services.py:1465` | MISSING, see 4.4. |
| 4 and 6. Telling the player what the step waits for | Nothing. Act options are left out of the list. | `src/world/missions/services/resolution.py:267`, `frontend/src/missions/components/BeatCard.tsx:153`, `src/actions/definitions/mission_commands.py:109` | MISSING, see 4.1. Staff can work around it. |
| 5. The feeling | The Feeling row, and `feel` | `src/world/magic/services/moods.py:137`, `frontend/src/magic/components/FeelingRow.tsx` | Works. Tried on both. |
| 5. Seeing that it was the right one | Option of kind Branch. Its visibility rule joins `has_resonance` and `has_condition`. | `src/world/predicates/predicates.py:343` and `:190` | Works. Tried on both. On the web it appears within ten seconds (`frontend/src/missions/queries.ts:596`). |
| 6. The pull | The Thread part of the Cast panel, and `pull=` | charged at `src/world/magic/services/techniques.py:1359` | Works. Tried on both. |
| 6. Knowing that they pulled | Nothing. The mission sees a cast and does not see the pull. | the list at `src/world/missions/constants.py:170` | MISSING, see 4.3. |
| 7. The Path | Branch options with the predicate `has_skill`, because a new character has 10 in the skill of their Path | `src/world/predicates/predicates.py:279`, `src/world/character_creation/constants.py:69` | Works as a stand in. Tried. A real test for the Path is MISSING, see 4.2. |
| 7. The end | A route with no target node, and the Epilogue | `src/world/missions/services/resolution.py:709`, `src/world/missions/models.py:168` | Works. Tried on both. |
| 8. The report | The role of the NPC who gave the mission | `src/world/missions/services/report.py:82` | Works. Tried on telnet. |

## 4. What is missing, smallest first

The tutorial can run today without any of these if staff use the workarounds. I would build 4.1, 4.2 and 4.3 before a new player sees it.

**4.1. The card says the wrong thing when a step waits for a cast.** On the web it says "There is nothing to do here. This mission goes on in another place." On telnet it says "(No options here; follow where the compass points.)" Both send a new player away at the most important moment.
Smallest change: send one yes or no with the step that says it waits for an act, and leave the line out when it is yes. The two lines are in the table above.
Until then: add a second option that asks her again and leads back to the same node. I tried it, and the wrong line goes away on both clients.

**4.2. No predicate asks for a Path.** The skill works only while each Path has its own skill, and only while the player has not put points in another Path's skill.
Smallest change: one more function, `has_path`, beside `has_skill`, and its line in the list at `src/world/predicates/predicates.py:672`. A `has_gift` is the same size, if the owner wants her to answer each Gift differently.

**4.3. A mission cannot wait for a pull.** I cast without a pull in step 6 and the door opened.
Smallest change: a new act, Thread Pulled, in the list at `src/world/missions/constants.py:170`. Report it when a cast has paid for a pull, beside the line that reports the cast. A pull in a fight is paid at `src/world/combat/pull_helpers.py:599`. Add the act to the two lists in the mission editor, `frontend/src/missions/pages/OptionPage.tsx:71` and `frontend/src/missions/components/NodeActionDialogs.tsx:56`. The new choice also needs a migration with no data in it.

**4.4. A character whose only technique harms a whole room cannot cast alone.** The game answers "A spell that harms everybody in a room can only be cast in a fight." In step 4 that is a wall. A technique that harms one enemy is fine. I cast one at nobody, on both clients.
Smallest change: at `src/world/scenes/cast_services.py:1465`, refuse only when somebody else is in the room.
Until then: give the second option in step 4 its own way on to step 5.

**4.5. The Loom ends by itself.** This is the old tutorial mission that asks for a woven thread. Every new character already has the thread to their Gift, so it was finished the moment I gave it to one. The check is at `src/world/missions/services/external_acts.py:54`.
Smallest change: do not count a thread to a Gift there. This plan does not use The Loom, but a player may meet it next.

**4.6. A mission cannot start a scene.** Casting and Feeling both need one, so a newcomer has to find one more button first.
Smallest change: a tick on the option beside Spawns instance, which starts a scene in the new room with the function the button already uses.

**4.7. A reloaded page ends the scene.** I reloaded the web page alone in the room. The scene ended and the feeling was gone. The code is `src/world/scenes/round_services.py:745`.
Smallest change: wait a minute after a lost connection before an empty scene is ended.

**4.8. Two rooms with one name.** Everybody's room has the name staff typed. Three characters were in the tutorial when one of them stepped out. On telnet the game then answered "More than one match" for the way back, though he could see only one.
Smallest change: when a name is matched to an exit, leave out the exits that character may not use.

**4.9. The door itself cannot give the mission yet.** It would be better if the player looked at the door and the story began. The game has this, a mission giver of kind Environmental Detail. It gave nothing, because it refuses a character who holds any mission that staff or the game handed out, and every new character holds the Academy orientation. After I finished the orientation, the door worked. The check is at `src/world/missions/services/trigger_dispatch.py:123`. A cooldown of zero also counts as twelve hours there, at line 148.
Smallest change: do not count the orientation and the first mission of a Beginning in that check, and let zero mean zero.

## 5. What staff type, in order

I opened these forms in the admin and took the names of the fields from them. I made my own rows with a script and did not type them into the forms. The mission editor in the web client covers most of the mission but does not show Themes, Difficulty, Location mode or Spawns instance, so use the admin for those.

### 5.1. Look first at what is already there

I cannot see the production database. On my empty one, the default rows left these gaps.

1. **Kindling config.** Under "What each strength gives" there must be rows for ranks 1, 2 and 3. Each needs a severity of 1 or more, or a feeling never kindles anything, and an earn percent above 0, or step 3 pays nothing. Under "Earned per result" the default rows give 2, 4 and 6.
2. **Thread pull costs.** Tier 1 with an empty Target kind. The seeded row costs 1 resonance and 1 anima.
3. **Resonances.** Every Primal resonance needs a Feeling. The default rows fill only Arderi and Fera.
4. **Mood options.** There were none.
5. **Thread pull effects.** There was none for a Gift.

### 5.2. Once for each Primal resonance

1. **Condition template.** Name: `Feeling <word>`. Category: any that fits. Properties: the same property as the resonance's Feeling. Default duration type: Scene. Max stacks: 3. Stack behavior: Intensity.
2. **Mood option.** Name: the word. Is active: yes. Condition: the one above. Fatigue category: Mental.
3. **Resonance.** Feeling: that property. Under "What kindles it", add a row with Situation "Their own feeling" and Strength empty.
4. **Thread pull effect.** Target kind: Gift. Resonance: this one. Tier: 1. Min thread level: 0. Effect kind: Flat bonus. Flat bonus amount: 2.

### 5.3. The theme

1. **Mission theme.** Name: `what moves you`. Player text: PLACEHOLDER It is what moves you.
2. On each Primal **Resonance**, under "What kindles it", add a second row. Situation: "What the scene is about". Setting: the theme `what moves you`. Strength: rank 1.

### 5.4. The mission

**Mission template**

| Field | Value |
|---|---|
| Name | PLACEHOLDER The shut room |
| Summary | PLACEHOLDER A student is behind a door that will not open. |
| Epilogue | PLACEHOLDER The door is open and she is asleep. |
| Level band min, max | 1, 3 |
| Risk tier | 1 |
| Report to role | empty. The mission then uses the role of the teacher who gave it. |
| Arc scope | Global |
| Cooldown | 0 |
| Reward group rule | All equal |
| Visibility | Restricted. Leave the rule empty until the mission is finished, and no player can see it. |
| Is active | yes |

**Mission nodes.** Conflict mode is Group Vote for all six.

| Key | Is entry | Location mode | Flavor text |
|---|---|---|---|
| `door` | yes | Anywhere | PLACEHOLDER Somebody is crying behind the door. |
| `answer` | | Spawned Instance | PLACEHOLDER She asks what you feel when it comes. |
| `show` | | Spawned Instance | PLACEHOLDER She asks you to show her, so start a scene and cast. |
| `feel` | | Spawned Instance | PLACEHOLDER Her magic pushes back, so say what you feel. |
| `pull` | | Spawned Instance | PLACEHOLDER Cast once more and pull the thread to your Gift. |
| `after` | | Spawned Instance | PLACEHOLDER She asks what you will do with yours. |

Until 4.1 is built, the flavor text is the only place that can tell the player which button to press.

**Mission options.** Source kind is Authored for all.

| Node | Order, key | Option kind | Other fields | Label (Authored ic framing) |
|---|---|---|---|---|
| `door` | 1 `in` | Branch | Spawns instance: yes. Instance name and Instance description: PLACEHOLDER | PLACEHOLDER Go in to her. |
| `answer` | 1 `tell` | Check | Authored check type: a social check. Difficulty: Trivial. Themes: `what moves you` | PLACEHOLDER Tell her what it feels like. |
| `show` | 1 `cast` | External Act | Required act: Technique Cast | PLACEHOLDER Cast. |
| `show` | 2 `ask` | Branch | | PLACEHOLDER Ask her what she wants to see. |
| `feel` | 1 `felt` | Branch | Visibility rule: see below | PLACEHOLDER Let it fill you. |
| `feel` | 2 `without` | Branch | | PLACEHOLDER Go on without it. |
| `pull` | 1 `cast` | External Act | Required act: Technique Cast, or Thread Pulled once 4.3 is built | PLACEHOLDER Cast. |
| `pull` | 2 `ask` | Branch | | PLACEHOLDER Ask her to hold on. |
| `after` | 1 to 5, one for each Path | Branch | Visibility rule: `{"leaf": "has_skill", "params": {"skill": "<skill of the Path>"}}` | PLACEHOLDER One answer for each Path. |
| `after` | 6 `unsure` | Branch | | PLACEHOLDER Say that you do not know yet. |

The rule for `felt` has one inner line for each Primal resonance:

```json
{"op": "OR", "of": [
  {"op": "AND", "of": [
    {"leaf": "has_resonance", "params": {"name": "Arderi"}},
    {"leaf": "has_condition", "params": {"key": "Feeling <word for Arderi>"}}
  ]}
]}
```

**Mission option routes**

| Option | Outcome tier | Target node | Outcome text |
|---|---|---|---|
| `door` `in` | empty | `answer` | PLACEHOLDER The door shuts behind you. |
| `answer` `tell` | Critical Success, Success, Partial Success (one row each) | `show` | PLACEHOLDER She stops crying to listen. |
| `answer` `tell` | Failure, Critical Failure (one row each) | `answer` | PLACEHOLDER She does not understand yet. |
| `show` `cast` | empty | `feel` | PLACEHOLDER She has never seen anybody else do it. |
| `show` `ask` | empty | `show`, or `feel` until 4.4 is built | PLACEHOLDER She says that anything will do. |
| `feel` `felt` | empty | `pull` | PLACEHOLDER It comes more easily now. |
| `feel` `without` | empty | `pull` | PLACEHOLDER You keep it to yourself. |
| `pull` `cast` | empty | `after` | PLACEHOLDER The door comes open. |
| `pull` `ask` | empty | `pull` | PLACEHOLDER She takes hold of your sleeve. |
| each `after` option | empty | empty, which ends the mission | PLACEHOLDER She thinks about that. |

**Back to the mission template.** Fill in the Availability rule. The numbers are the ids of the missions, and an id can change when rows are copied to another database, so check them there.

```json
{"op": "AND", "of": [
  {"op": "OR", "of": [
    {"leaf": "has_completed_mission", "params": {"template_id": <first mission of one Beginning>}},
    {"leaf": "has_completed_mission", "params": {"template_id": <first mission of another>}}
  ]},
  {"op": "NOT", "of": [
    {"leaf": "has_completed_mission", "params": {"template_id": <this mission>}}
  ]}
]}
```

### 5.5. The teacher

1. **NPC role.** Name, Description and Default description template: PLACEHOLDER. Default rapport starting value: 0. Is active: yes.
2. Stand in the Academy and type `functionary place <role>=<name>`. There is no admin page for this. I made the row with a script and did not try the command.
3. **NPC service offer.** Role: the teacher. Kind: Mission. Label: PLACEHOLDER Go in to her. Draw mode: Menu. Rapport requirement: 0. Is final: yes.
4. **Mission offer details.** Offer: the one above. Mission template: the id of the mission. Role cooldown duration: 0. If this is left at a day, a player who gives up cannot try again until tomorrow.

## 6. What I saw

I made an empty database, pressed the game's own seeders, and added made up rows. Three new characters went through the real submit and approve requests of character creation. I played on telnet and in the built web client.

* A new character arrives with a thread to their Gift at level 0, no resonance points, 10 in the skill of their Path, and the Academy orientation.
* On telnet, two characters played the mission from the door to the end. One had a technique that helps, and the other had one that harms.
* On the web, a third player did step 5 to the end: Start Scene, the Feeling, the new choice, the pull and the last answer. The first steps of that run were on telnet.
* I set every roll to Failure. The answer led back to the question and cost nothing. The cast failed and the mission went on.
* The step 6 panel showed "1 Arderi (9 available)" and "Bonus to this cast +2" before the cast.
* A player who logged out inside the room came back inside it. The scene was gone, and the mission was where it had been.
* Giving up from inside the room put the character back in the Academy, and the teacher offered the mission again at once.
* Taking the offer on the web failed once with "No interaction in progress for this session." A second browser was running then. It worked when I tried it alone. I did not find the cause.
* A second cast within a few seconds of another command was refused once, with "still on cooldown for 2 seconds". A newcomer may meet that.
* Telnet says "This mission is complete" at step 7, though the report to the teacher is still to come.

I did not try these:

* The real Gifts, Paths, techniques and moods, because I have only made up ones.
* The mission exactly as it is typed in part 5. My rows had one answer for each of two feelings, one Path, and no "go on without it".
* The offer after a real first mission.
* The report on the web.
* Whether the teacher offers the mission again between its end and the report.
* A phone.
* A person who has never played.

## 7. For the owner to decide

* **The old tutorial.** First Spark asks for one cast and nothing else, and this does the same thing better. A Simple Job waits for First Spark. If First Spark is switched off, A Simple Job should wait for this mission.
* **Burning.** Issue #5356 also asks for a fight nobody can die in, where the player burns past the safe amount. I would make that a second mission, given after this one. A fight has its own screen, and this one is already full.
* **Coin.** The mission pays none. If it should, add a reward to the last routes.

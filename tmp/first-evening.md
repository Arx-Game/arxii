# A first evening: findings not repaired yet

The play-through was on 2026-12-27. It used the branch `claude/alpha-tryout`. Players used a desktop,
a phone of 390 by 844, and telnet. A Game Master and staff played too.

The database was built from the models and held sample content. Numbers such as damage and
health may differ from the live game. File lines are those of `main` on the same day.

**Proven** means it was seen in play. **Suspected** marks a cause or a rule that was only read in
the code, or not checked. Two faults were repaired in #5992 and two in #5993. They are not listed.

## Repair soon

### 1. A fight on a phone
- **Where:** `frontend/src/scenes/components/ActionPanel.tsx:740` (the round button) and
  `frontend/src/combat/components/CombatMainMap.tsx:37` (the map's height).
- **Steps:** Join a fight on a phone. The room has no positions. Write a pose.
- **What happened:** The round button with crossed swords covered Send. An empty black map took
  much of the screen.
- **What should happen:** Send can always be pressed. A map with nothing to show takes no room.
- **Status:** Proven. The two lines were found afterwards by reading.

### 2. Fights are silent on telnet
- **Where:** `src/world/combat/duels.py:486` (accepting a duel) and
  `src/actions/definitions/rounds.py:315` (the answer to whoever begins a round).
- **Steps:** Play one person on telnet only. A GM starts a fight with them. Then challenge
  somebody to a duel, who accepts on the web.
- **What happened:** No line said that the fight or the round had begun, or that the duel was
  accepted.
- **What should happen:** Each of the three is told on telnet.
- **Status:** Proven. The lines are where the event happens. The missing message was not traced.

### 3. Speaking while unconscious, on telnet
- **Where:** `src/actions/definitions/communication.py:723` (`SayAction`) and `:874`
  (`PoseAction`).
- **Steps:** Lose a fight on telnet. Type `say hello` while a second character watches.
- **What happened:** The player got no answer. The others in the room received the line.
- **What should happen:** Either the line is refused with a reason, or the speaker sees it too.
- **Status:** Proven. The cause is not known. Which of the two is right is a design choice.

### 4. Damage against opponents
- **Where:** `src/world/combat/scaling.py:324` (`compute_opponent_stat_block`).
- **Steps:** Add an opponent of a low tier. Strike it with a new character.
- **What happened:** A new character with Strength 50 did 1,581 damage to an opponent with 80
  health. Another did 344 to one with 30.
- **What should happen:** A first fight lasts more than one blow.
- **Status:** The numbers were seen. That the live game does the same is suspected. The sample
  content may be the cause, so check the live numbers first.

### 5. Code words at a knockout
- **Where:** `src/world/vitals/seeds.py:534` and `:536`.
- **Steps:** Let a character fall to zero health.
- **What happened:** Players read `knocked_out_cold` and `shrug_it_off`.
- **What should happen:** Players read plain words.
- **Status:** Proven. At least five places show these labels, so changing one is not enough.

### 6. An item from a GM arrives unannounced
- **Where:** `src/world/items/services/narrative_grants.py:20` and
  `frontend/src/inventory/components/InventorySidebarPanel.tsx:25`.
- **Steps:** Open Items as the player. A GM uses Grant Item.
- **What happened:** The player was not told. The open panel stayed empty until a reload.
- **What should happen:** The player learns that an item arrived, and the panel shows it.
- **Status:** Proven. Suspected cause: the panel reads again only after the player's own actions.
  The service hides who gave the item on purpose. That can stay.

### 7. The first press on Play
- **Where:** `frontend/src/game/components/GameWindow.tsx:848`.
- **Steps:** Sign in with one approved character. Press Play.
- **What happened:** The page said "Choose a character to enter the world." The only character was
  already shown at the top. Pressing the name works, but nothing says so.
- **What should happen:** The page offers a button that enters the world as that character.
- **Status:** Proven.

### 8. The Wardrobe after a reload
- **Where:** `frontend/src/inventory/pages/WardrobePage.tsx:243` (`handleWear`).
- **Steps:** Enter the world. Open the Wardrobe. Reload the page. Press Wear.
- **What happened:** The player was no longer in the world. Wear did nothing and said nothing.
- **What should happen:** Wear works, or the page says that the player must enter the world first.
- **Status:** Proven.

### 9. A strike takes two buttons
- **Where:** `frontend/src/combat/components/StrikeControl.tsx` and
  `src/actions/definitions/combat_maneuvers.py:59` (the sentence).
- **Steps:** Pick Strike and a target. Declare ready without pressing the inner Strike button.
- **What happened:** The answer was "You have not declared an action yet."
- **What should happen:** One press is enough, or the page says which button is still missing.
- **Status:** Proven.

### 10. Who is ready
- **Where:** `src/world/combat/serializers.py:2451` and
  `frontend/src/combat/sections/RoundFlow.tsx:199`.
- **Steps:** Three players are in one round. Two are ready. Look at the page of any of them.
- **What happened:** Each player saw only their own mark, so "1/3 acted" stayed.
- **What should happen:** The count includes everybody who is ready.
- **Status:** Proven. The server sends each player only their own action, and the page counts
  those. A repair needs a count that does not say what the others chose.

## Small

### 11. The note on a character that was sent back
- **Where:** `frontend/src/character-creation/components/ReviewStage.tsx:417`.
- **Steps:** Staff ask for changes. Open the character again as the player.
- **What happened:** The note was far down the page.
- **What should happen:** The note is the first thing the player reads.
- **Status:** Proven.

### 12. A pose that starts with your own name
- **Where:** `src/world/scenes/line_rendering.py:42`.
- **Steps:** Play Brenna Fatui. Type `pose Brenna leans on the bar`.
- **What happened:** The room read "Brenna Fatui Brenna leans on the bar".
- **What should happen:** The name appears once.
- **Status:** Proven. The check knows only the full name, so a first name alone is not recognised.

### 13. Letters on telnet need the full name
- **Where:** `src/actions/definitions/missives.py:200`.
- **Steps:** Send a letter on telnet and give only a first name.
- **What happened:** The person was not found.
- **What should happen:** A first name that fits one person is enough.
- **Status:** Proven. The rule may be deliberate.

### 14. A language you do not have
- **Where:** `src/actions/definitions/language.py:46`.
- **Steps:** Type `speak` and a language your character lacks.
- **What happened:** The answer was "That is not a valid target."
- **What should happen:** The answer says that you do not know the language.
- **Status:** Proven.

### 15. Call Check for a Junior GM
- **Where:** `src/actions/definitions/gm_adjudication.py` (`gm_invoke_check` asks for a Senior GM)
  and `frontend/src/scenes/components/GMAdjudicationPanel.tsx:1684` (the tab).
- **Steps:** Run a scene as a Junior GM. Use the Call Check tab.
- **What happened:** The tab was offered and always refused.
- **What should happen:** A GM sees only the tools that will accept them.
- **Status:** Proven. The panel's own comment says that it asks for no GM level on purpose.

### 16. Defeated opponents stay in the room
- **Where:** `src/world/combat/services/encounter/completion.py:31` removes their bodies.
- **Steps:** Defeat an opponent. Look at the room.
- **What happened:** The opponent was still listed.
- **What should happen:** A defeated opponent is gone, or is shown as fallen.
- **Status:** Seen. Whether the body stays after the fight has ended is only suspected.

### 17. Two full stops in the status line
- **Where:** `src/flows/object_states/character_state.py:346`.
- **Steps:** Type `look` at a character with a condition.
- **What happened:** The status line ended with two full stops.
- **What should happen:** It ends with one.
- **Status:** Proven. The line adds a full stop, and the condition's own text ends with one.

### 18. No answer to a petition
- **Where:** `frontend/src/staff/pages/StaffPetitionDetailPage.tsx:168`.
- **Steps:** Send a petition as a player. Open it as staff.
- **What happened:** Staff can mark it as reviewed or dismissed. They cannot write to the player.
- **What should happen:** Staff can answer, and the player reads the answer.
- **Status:** Proven. This may be a new feature and not a fault. The owner decides.

### 19. Slow pages after quick reloads
- **Where:** Not known.
- **Steps:** Reload the server three times within a short time. Load a page.
- **What happened:** Pages took about 10 seconds.
- **What should happen:** Pages load at the usual speed.
- **Status:** Seen once. The test machine was small. Suspected.

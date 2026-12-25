# Combat

## Start here

A fight is played in rounds. In each round everybody chooses what to do, and then the game plays it all out. Nobody has to type quickly.

You might cast a technique, strike with a weapon, step in front of a friend, talk a foe down, or run. You write what your character does, and the game rolls to see how well it goes.

Fights are where your magic gets to work. A thread is a tie your magic draws on, and pulling it at the right moment can turn a lost fight. Anima is the magical energy that casting spends. Friends help just as much. One can guard you while you gather yourself, and you can cover them while they flee.

The game defends for you. Your job each round is to choose your one main action and then say you are ready.

A good first fight is a duel with another player. That kind of duel cannot kill you, and you can give up whenever you like.

## Help entries

### Duel
Aliases: duels, challenge, sparring
Mouse-over: A duel is a fight between two characters that you must both agree to.

One of you challenges and the other accepts. You must be in the same room.

A duel between players cannot kill either of you. It ends when one is beaten, gives up, or flees. This is the friendly way to practice.

On the web, click the other character's name and press Challenge to a duel. On telnet, type duel challenge <name>, and your partner types duel accept.

A GM, who is a person running a story, can also offer a duel that can kill. The game warns you and asks you to accept that risk first.

### Encounter
Aliases: fight, combat, open encounter
Mouse-over: An encounter is one fight, from the first round to the last.

A GM is a person who runs a story and plays your foes. A GM starts most fights. Casting something harmful at another character can also start one.

In an open encounter you can join or leave between rounds with the Join Encounter and Leave Encounter buttons. On telnet, type combat join or combat leave.

If you see Observer, you are watching and not fighting.

### Round
Aliases: rounds, declare, declaration, ready
Mouse-over: A round is one turn of a fight, where everybody chooses first and then it all happens.

You declare what you will do, and then you mark yourself ready. In a duel between players, or a fight without a GM, the round plays out when everybody is ready. A GM's fight may run on a clock.

On telnet, type combat ready after your action. On the web, the button under your choices sends it.

### Focused action
Aliases: main action, passive action
Mouse-over: Your focused action is the one main thing your character does in a round.

You get one each round. It might be a cast, a strike, or a maneuver such as fleeing.

Every technique is physical, social, or mental. A technique of a different kind from your main one may go alongside it as a passive action. On telnet, type cast/secondary with the technique.

Type combat with nothing after it to see what you have declared.

### Effort
Aliases: effort level
Mouse-over: Effort is how hard your character tries, and trying harder tires you more.

You choose it with your action. The choices run from very low to extreme, and medium is the usual one.

More effort helps your roll and builds more fatigue. On telnet, add effort=high, or another level, to a cast.

### Strike
Aliases: attack, weapon attack
Mouse-over: A strike is an attack with a weapon or your bare hands.

A strike uses no technique. The game rolls to hit and then rolls damage.

On the web, choose Strike, a weapon if you like, and a target. On telnet, type strike <opponent>, or strike <opponent> with <weapon>.

### Health
Aliases: hit points, damage, wounds
Mouse-over: Health is how much harm your character can still take.

Attacks that land take health away. Armor, your level, and some conditions soften the blow.

If a blow would take you below zero, your anima can absorb part of it by itself. This does not apply when another player's character hurt you.

A healer can treat wounds, but healing rarely fixes one completely. Type wounds <name> to look and treat <name> to help.

### Defense
Aliases: defend, dodge, dodging
Mouse-over: Your character defends by themself, though you can plan how they dodge.

When a foe attacks, the game rolls your defense. Success avoids the hit. You do not need to spend your action.

If you have a way to dodge, you can plan where you land and what you use. Use the Reactions panel, or type combat dodge and combat dodgewith.

Some attacks hit a whole area. Your defense cannot stop those, so you have to move out.

### Guard
Aliases: interpose
Mouse-over: Guard an ally by stepping into a blow aimed at them.

Guarding takes your whole round. You can guard one ally or anyone. It tires you only if it actually happens.

On the web, choose Guard anyone or a name, and press Guard. On telnet, type combat interpose <ally>, or combat interpose alone for anyone.

You can also guard with a protective technique, which costs anima.

### Shelter
Aliases: succor
Mouse-over: Shelter one ally from a danger around you, such as poison in the air.

Use this against a hazard and not against a foe's blow. It takes your whole round. On the web, choose Shelter an ally and press Succor. On telnet, type combat succor <ally>.

### Flee
Aliases: run, escape, cover
Mouse-over: Try to get out of the fight, which takes your whole round.

The game rolls at the end of the round. You may get away, get away at a cost, or fail. Stronger foes make it harder. Friends who cover you make it easier. Covering a friend takes your whole round too.

On the web, press Flee. To help a friend, choose Cover an ally. On telnet, type combat flee or combat cover <ally>.

### Yield
Aliases: surrender, give up
Mouse-over: Give up a duel, which you then lose.

On the web, press Yield Duel. On telnet, type combat yield. If the other player has gone away, you can end the duel and nobody wins.

### Rally
Aliases: rallying
Mouse-over: Inspire an ally so that their next action goes better.

Rallying uses only your social action, so you can still do something physical or mental in the same round. It can also make your ally's next Dig deep free. If you name one of your ally's resonances, you kindle it for the fight.

On the web, press Declare Rally. On telnet, type combat rally <ally>, or combat rally <ally>=<resonance>.

### Dig deep
Aliases: digdeep
Mouse-over: Try once a round for a stronger cast, and get more tired doing it.

This does not use your action. The game makes a roll, which is a result decided partly by chance. If it works, your intensity goes up. You gain fatigue even if it fails, unless a friend's rally made it free.

On telnet, type combat digdeep. Name a kindled resonance after it for a bigger surge.

### Taunt
Aliases: demoralize, parley, mark foe
Mouse-over: Talk to a foe to make them attack you, frighten them, or persuade them to stop.

Taunt makes a foe turn on you. Demoralize frightens them, and a foe who loses their nerve runs. Parley persuades them to stop, once they are shaken or already think well of you.

On the web, open a foe's menu under Combatants. On telnet, type combat taunt, combat demoralize, or combat parley with a name.

Mark points out a foe without using your action. It helps only covenant companions whose roles make use of it.

### Position
Aliases: range, move, out of reach
Mouse-over: Where your character stands decides who you can reach.

The ground you fight on is divided into named places. If something is out of reach, move closer.

On the web, use the Move buttons. On telnet, type position to see the places and position <name> to go there.

### Wind-up
Aliases: wind-ups, telegraph
Mouse-over: A wind-up is a big attack that you can see coming.

It appears under Wind-ups and lands in a later round. Use that time. You can guard a friend, move away, or strike first.

### Wait for an opening
Aliases: await, opening
Mouse-over: Hold your technique until a foe comes within reach or attacks you.

Your technique hits the first foe who comes within reach or attacks you. On telnet, type combat await <technique>.

### Combo
Aliases: combos, combined attack
Mouse-over: A combo is an attack that several fighters make together.

Each needed action has to come from someone in the fight, and you have to know the combo. When it is ready, press its Upgrade button. On telnet, type combat combos to look and combat combo <name> to join.

### Clash
Aliases: clashes
Mouse-over: A clash is a contest between you and one foe that lasts several rounds.

A meter shows who is winning. You add a technique under Clash Contributions to push it your way. On telnet, type clash.

### Standoff
Aliases: standoffs
Mouse-over: A standoff is your chance to talk before the fighting starts.

Before the first round you can study a group of foes and try to move them with words. You can also choose to fight.

On telnet, type standoff, then standoff read <group>, standoff press <approach> on <group>, or standoff fight.

### Fatigue
Aliases: tired, exhaustion, rest
Mouse-over: Fatigue is how tired your character is, and it makes your rolls worse.

You have separate physical, social, and mental fatigue. Your actions add fatigue. You go from Fresh to Exhausted, and each step hurts your rolls more. Pushing hard when you are nearly spent can make you collapse.

Some fatigue fades with time. Sleep clears it. You can also type rest, which costs action points.

### Covenant
Aliases: covenants, vow, engage
Mouse-over: A covenant is a sworn group that is stronger when its members fight together.

Each member has a role. Your role's bonuses apply only while you are engaged, which means actively serving in it. On telnet, type covenant engage.

A thread on your role can be pulled only while you are engaged.

### Knocked out
Aliases: unconscious, wake
Mouse-over: A knocked out character cannot act until they wake.

A heavy blow or very low health can do this. You can type wake to try once each round, and you will succeed in the end. Your friends can finish the fight without you.

### Bleeding out
Aliases: dying, death
Mouse-over: Bleeding out means your character is dying, in stages, with chances to resist.

A hit that takes you below zero health, after your anima has absorbed what it can, can force a check against death. If you fail it, you start bleeding out. Death is never instant. You move through stages and roll to resist at each, and friends can help.

If your character does die, you can still watch and pose in a limited way until you retire them.

## New player guide

This takes you through a duel with another player. Ask somebody for a practice fight first.

1. Get ready. Stand in the same room as your partner. Type sheet/magic or open Magic on your sheet to remember your techniques.

2. Challenge. On the web, click your partner's name and press Challenge to a duel. On telnet, type duel challenge <name>.

3. Accept. Your partner presses Accept on the notice, or types duel accept. Either of you can say no.

4. Look at the fight. The fight panel shows Your Turn, your health and anima, and who is fighting. On telnet, type combat.

5. Choose your action. On telnet, read step 6 before you send a cast, because a thread pull goes in the same line. On the web, pick a technique or Strike under Focused Action, then a target. Leave the effort on medium. On telnet, type cast <technique> at <name>, or strike <name>.

6. Add a thread if you have resonance. Press Pull Threads, pick your Gift thread and the lowest tier, and press Select Pull. On telnet, add pull=<thread>:<resonance> tier=1 to your cast.

7. Say you are ready. Press Submit and mark ready. On telnet, type combat ready. The round plays out when you have both done this.

8. Read the result. Then write a pose, which is a few lines about what your character does and how they take it.

9. Carry on. Choose a new action each round. If your anima runs low, strike instead. If you are badly hurt, give up the duel, as step 10 shows.

10. End the duel. It ends when one of you is beaten, flees, or gives up. To give up, press Yield Duel or type combat yield. Then press Dismiss on the result.

11. Afterward. Write a pose about the fight, press Reaching for under it, and pick something you did. This can earn you resonance. Type rest if you are very tired.

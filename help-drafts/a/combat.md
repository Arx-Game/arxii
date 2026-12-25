# Combat

## Start page

Combat is what happens when your roleplay turns into a fight. It is played in rounds, and most rounds wait until you have chosen.

In each round, everybody chooses what their character will do. You might strike with a sword, cast a technique, guard a friend, or run. When everybody has chosen, the round plays out in order. Then you see what happened, write about it if you like, and choose again.

Magic is much stronger than a weapon. Your character has threads, which are magical ties to people and things that matter to them. They also have resonance, the strong feelings behind their magic. If you pull a thread and burn resonance, you can win a fight that you would lose with a sword alone. Fights often get harder as they go on, so do not keep everything for later.

You can also help each other. You can guard a friend, or Rally them so that they hit harder. If your characters belong to the same covenant, each one has a role that makes the whole group better.

Not every fight can kill. If you are not sure, ask the game master. A fight in which nobody can die is a good place to try things.

A character who is badly hurt may be knocked out, and then friends have to save them.

The guide at the end takes you through a first fight. You can look up the entries while you are fighting.

## Help entries

### Combat
Aliases: fight, fighting, encounter, join encounter, combat rail
Mouse-over: A fight in rounds. Everybody chooses first, and then the round plays out.

Combat is a fight that is played in rounds. In each round you choose one main action, and then everybody's choices play out together.

A fight usually starts because a game master sets it up, because a mission leads to it, or because somebody casts a hostile technique.

On the web page, the fight opens beside the scene. Your choices are there under Turn, and you can see who is hurt. On telnet, type combat and nothing else to see how things stand.

If you arrive late, you may be able to join between rounds. Press Join Encounter on the web page, or type combat join.

The fight ends when no enemy is still fighting, when your side has lost, or when everybody has fled.

### Round
Aliases: rounds, turn, focused action, passive actions, ready, submit declarations
Mouse-over: One step of a fight. Everybody chooses an action, and then they all happen.

A round is one step of a fight. First everybody chooses, and then the choices happen one after another.

You get one main action, such as a strike or a cast. Beside it you can often do some smaller things, such as Rally a friend, dig deep, or move.

On the web page, choose your action and press the submit button at the bottom. On telnet, type your action and then combat ready.

Some fights wait until everybody is ready. Others have a timer, or the game master ends the round. If you choose nothing, your character holds back.

A covenant role can make your character act early in the round. A character who has no role acts after most enemies.

### Strike
Aliases: strikes, attack, weapon attack, thrown, enchant with, bare hands
Mouse-over: A plain attack with a weapon or bare hands. It costs no anima.

A Strike is a plain attack with a weapon or with bare hands. Anybody can do it.

On the web page, choose Strike, pick the enemy and the weapon, and press Strike. On telnet, type strike <enemy> with <weapon>. Leave out the weapon to use bare hands.

The game rolls to see if you hit, and then to see how badly you hurt them. If you miss, your character's intensity goes up. Intensity is the power they are letting through, so their next attack is stronger.

Some techniques can be put into a weapon. Choose one under Enchant with, or add using <technique> on telnet. You pay its anima whether you hit or not.

A Strike is a good choice when anima is low.

### Effort
Aliases: effort level, very low effort, high effort
Mouse-over: How hard your character tries. They roll better if they try harder, and tire faster.

Effort is how hard your character tries at one action. More effort gives a better roll and costs more fatigue.

On the web page, pick a level under Effort when you choose your action. On telnet, add effort=high to the end of the line. If you leave it out, your character makes a medium effort.

Low effort is almost free, so use it when the action is not important. Save the highest effort for a moment that decides the fight. A very tired character who tries that hard may collapse.

### Fatigue
Aliases: tired, exhausted, exhaustion, physical fatigue, social fatigue, mental fatigue, rest
Mouse-over: How tired your character is. A tired character rolls worse.

Fatigue is how tired your character is. There are three kinds, which are physical, social, and mental. Swinging a sword costs the first kind, and arguing costs the second.

A tired character rolls worse. If they are exhausted and still push hard, they may collapse.

Some of it goes away by itself every few hours of game time. Once in each day of game time, sleep takes it all away. Rest also takes it all away, but it costs action points and your character must be at home.

On the web page, the Status panel shows your fatigue and has buttons for Rest and Sleep. On telnet, type rest or sleep.

### Health
Aliases: hurt, wound, wounds, injury, treat, healing
Mouse-over: How much harm your character can take. With low health they can be knocked out.

Health is how much harm your character can still take. When it gets low, each new blow may knock them out. When it runs out, their anima may still block a blow. If it does not, they may be dying.

A single very hard blow can leave a serious wound that stays after the fight.

A friend can help. Some techniques heal, and they work best soon after the blow. Healing never closes a wound completely, so it is worth guarding each other. A character can also treat somebody without magic.

On the web page, Vital Pools shows your health in a fight. On telnet, type wounds <name> to see what can be healed, and treat <name> to try to help them.

### Knocked out
Aliases: knockout, unconscious, wake, dying, bleeding out, death, dead, defeat
Mouse-over: What can happen when your character is badly hurt, and how they get up again.

A character who is knocked out cannot act until they wake. On telnet, type wake to try to get up. On the web page, press Wake in the Status panel. Waking gets easier the longer they are out.

If a blow takes them below nothing, the game first spends their anima to block it. If that is not enough, they may start Bleeding Out. The bleeding grows worse each round unless somebody helps them or they hold on by themselves.

A character can really die this way. Another player's character can never kill yours, but they can knock yours out.

If a friend falls, heal them with a technique or type treat <name>, and guard them until they are safe.

### Dodging
Aliases: dodge, defense, defend, reactions, reaction, dodge plan, brace, leap clear
Mouse-over: Your character defends by themselves. You choose how, and whether to use magic.

Your character defends themselves without being told. When an enemy attacks, the game rolls for them, and a good roll means that the attack does nothing.

If your character knows a technique that helps them get away, they use it and pay its anima. Each reaction in the same round makes the next one harder, so many enemies at once are dangerous.

On the web page, look at Reactions during your turn. You can choose a place to dodge to, pick the technique, or turn magic off. On telnet, type combat dodge <place>, or combat dodge off.

You can also let the game pull your threads for defense when somebody attacks you. On telnet, type combat autopull 1 for the lowest tier, and combat autopull off to stop.

### Guard
Aliases: interpose, guarding, protect, guard anyone, guarded by
Mouse-over: Standing ready to step in front of an attack on a friend.

To Guard is to stand ready to step in front of an attack on a friend. If your character does it well, the friend is not hurt at all. If they do it fairly well, they stop part of the harm.

On the web page, find Guard under Maneuvers, pick a friend or Anyone, and press Guard. On telnet, type combat interpose <name>, or combat interpose with no name to guard anybody.

It is your main action for the round. If nobody attacks your friend, it costs you no fatigue.

Some protective techniques can be used to guard. Add with <technique> on telnet, or choose it in the list on the web page.

### Cover and Flee
Aliases: cover, flee, fled, run, escape, retreat
Mouse-over: Flee is trying to leave a fight. Cover helps a friend to get away.

To Flee is to try to get out of the fight. It is a roll, and it happens at the end of the round. If it fails, your character is still there. Stronger enemies are harder to get away from.

To Cover is to help a friend who is fleeing. It does nothing unless they flee in the same round, so tell each other first.

On the web page, both are under Maneuvers. On telnet, type combat flee, or combat cover <name>.

If the game says that you cannot win this fight, run.

### Succor
Aliases: shelter, shelter an ally
Mouse-over: Sheltering a friend from something harmful around them, such as poison gas.

To Succor is to shelter a friend from something harmful around them, such as poison gas or burning sunlight. It works for one round.

This is different from Guard. Guard stops an attack that somebody makes. Succor protects from harm that comes from the place itself.

On the web page, find Shelter an ally under Maneuvers, pick the friend, and press Succor. On telnet, type combat succor <name>.

It is your main action for the round, so the friend should use the time to get out.

### Rally
Aliases: rallied, declare rally, remind them of
Mouse-over: Encouraging a friend in a fight, which gives your friend more power.

To Rally is to encourage a friend, and it makes them fight harder. Your character shouts something, and the friend's intensity goes up.

You can also name one of their resonances. If it goes well, that resonance is kindled for the rest of the fight. This is one of the best things you can do for a friend who is about to use strong magic.

On the web page, find Rally, choose the friend, choose a resonance under Remind them of, and press Declare Rally. On telnet, type combat rally <name>=<resonance>.

A Rally can also help a friend who is losing control of themselves. You can do it beside your main action, so you still get to fight.

### Dig deep
Aliases: digdeep, digging deep, surge
Mouse-over: Pushing yourself for more power. You can do it once a round, and it is tiring.

To dig deep is to push yourself for more power. If the roll goes well, your character's intensity goes up. You can try it once each round, and it does not use your main action.

It costs fatigue even if it fails. If a friend has Rallied you well, one try may cost no fatigue.

If you name a resonance that is kindled, you gain more intensity.

On the web page, press Dig deep during your turn. On telnet, type combat digdeep, or combat digdeep <resonance>.

Do it before a big cast. Watch your control as well, because more intensity can make magic go wrong.

### Giving in
Aliases: give in, fury, hold steady, berserk, surrendered
Mouse-over: Letting a kindled resonance take over. You lose control and gain power.

Giving in means letting a kindled resonance take over your character. A resonance is a feeling behind their magic, and it is kindled when something here has woken it. They lose some control for the rest of the fight, and a roll decides how much intensity they gain for it.

You can only give in to a resonance that is kindled. The more strongly it is kindled, the further your character can go. At the deepest step they go berserk, and you no longer choose freely what they do.

On the web page, look for Give in, and pick the resonance and how far to go. On telnet, add givein=<resonance>:<step> to your cast.

It lasts for the whole fight, so do it when you mean to finish things.

### Taunt
Aliases: provoke, taunting
Mouse-over: Making an enemy angry at you, so that they leave your friends alone.

To Taunt is to make an enemy angry at your character, so that the enemy is more likely to attack your character next. It is a good way to protect a friend who is badly hurt.

On the web page, open the menu on the enemy and choose Taunt. On telnet, type combat taunt <enemy>.

It is your main action for the round. Do it with a character who can take a blow, and tell the others, so that somebody can guard you.

You can also taunt another player's character. They roll to keep their temper, and they may gain power from their anger.

### Morale
Aliases: demoralize, parley, faltering, broken, steady, falter
Mouse-over: How much fight an enemy still has. When it breaks, they run.

Morale is how much an enemy still wants to fight. When it gets low, they attack less well. When it breaks, they run away, and you do not have to beat them down.

To Demoralize is to attack morale with words. On the web page, open the menu on the enemy and choose Demoralize. On telnet, type combat demoralize <enemy>.

A great display of power also frightens the enemies who see it. So a big cast can end a fight that a dozen small blows would not.

When an enemy is already shaken, you can Parley, which means to talk them down. Type combat parley <enemy>, or choose it in the same menu.

### Mark a foe
Aliases: mark, marked by, marking
Mouse-over: Pointing out one enemy to your covenant. Some roles are stronger against it.

To Mark a foe is to point out one enemy for your covenant to go after. It does nothing by itself. Some covenant roles become stronger against an enemy that a friend has marked.

It is free, so you can still do your main action. You can mark one enemy at a time.

On the web page, open the menu on the enemy and choose Mark. On telnet, type combat mark <enemy>.

Even without a covenant, it tells the others whom you want to bring down first.

### Combo
Aliases: combos, combo upgrades, open slot, revert combo upgrade
Mouse-over: Two or more characters who use the right actions together for a bigger effect.

A combo is a stronger attack that several characters make together. Each of them must do a certain kind of action in the same round.

The game shows you when one is taking shape and what it still needs. If it says that it needs one more, you may be the one who can finish it.

On the web page, look for Combo Upgrades during your turn. On telnet, type combat combos to see them, and combat combo <name> to join your action to one.

Combos are very good against a boss, because they can hurt an enemy whose protection stops ordinary blows. You find new ones by trying things together.

### Clash
Aliases: clashes, clash of wills, clash contributions, commit to clash
Mouse-over: A struggle against one enemy that lasts several rounds. Friends can join in.

A Clash is a struggle of power against one enemy that goes on for several rounds. Picture two beams of light that push against each other.

The page shows how far each side has pushed. Each round, characters can put a technique into it, and good rolls push the struggle your way. Several friends can push together.

On the web page, look for Clash Contributions during your turn and press Commit to clash. On telnet, type clash <enemy> with <technique>.

You can pull a thread and burn resonance on a Clash too. This is a good place to do it, because winning one can change the whole fight.

### Boss
Aliases: bosses, wall, vulnerable, enraged, phase
Mouse-over: A very strong enemy with a wall that you must break before you can hurt it well.

A boss is an enemy that one character should not fight alone. It has a wall, which means a protection that stops much of the harm you do.

You break the wall together. Damage helps, and so do combos and weakening magic. Everybody who does something useful in a round wears it down a little, and something that nobody has tried yet counts for more.

When the wall breaks, the boss is Vulnerable for a short time. That is the moment to burn resonance, so agree on it beforehand.

A boss may also change how it fights when it is hurt. The game tells you when that happens.

### Wind-up
Aliases: wind-ups, windup, called out, staggers, area attack
Mouse-over: A big attack that an enemy prepares in the open. You have time to stop it.

A wind-up is a big attack that an enemy prepares for a round or more before it lands. The game tells everybody, so you have time to do something.

If you hit the enemy while they prepare, the attack gets weaker. If enough hits land, it does not happen at all.

Some of these attacks cover a whole place. Then a dodge on the spot does not help, and you have to leave that place before it lands.

On the web page, look for Wind-ups. On telnet, type combat to see who is preparing what.

When you see one, stop and talk to the others for a moment. Decide who hits, who guards, and who moves.

### Moving in a fight
Aliases: position, positions, move, movement, out of reach, take flight
Mouse-over: Going from one place on the map to another during a fight.

A fight happens on a map of places, such as a doorway or a balcony, and your character stands in one of them. Moving does not use your main action, but there is a limit to how far you can go in a round.

Many attacks only reach the same place or the next one. If the page says that an enemy is out of reach, move first.

An enemy may hold a place. If you step in, you have to stop there, unless you roll to get past them.

On the web page, click a place on the map or use the Move buttons. On telnet, type position to see the places, and position <place> to go there.

### Consider
Aliases: assess, threat, study for threat
Mouse-over: Judging how dangerous an enemy is before you fight them.

To Consider an enemy is to judge how dangerous they are. You get an answer in words, not in numbers.

If your character reads the enemy badly, they will be sure of a wrong answer, and the game does not tell you. You get only one try for each enemy in a fight.

On telnet, type consider <enemy>. On the web page you can do this when the enemy is a person. Click their name in the scene and look for Threat.

It is a good habit in the first round. If two of you get different answers about the same enemy, let your characters talk about it.

### Standoff
Aliases: standoffs, press, terms, emboldened
Mouse-over: The moment before a fight, when you can still talk your way out of it.

A standoff is the moment before a fight, when both sides are ready and nobody has struck. You can still end it with words.

Your characters can read the other side to find out what they want. Then you can press them, or offer them terms. If both sides agree, there is no fight.

On the web page, the Standoff card shows what you know and what you can try. On telnet, type standoff to see the same.

If you push too hard, they lose patience and attack first.

If you would rather fight, press Fight on the Standoff card, or type standoff fight.

### Covenant
Aliases: covenants, covenant of the durance, war covenant, covenant of battle, covenant of the court
Mouse-over: A group bound by a magical oath. Fighting together makes all of them stronger.

A covenant is a group of characters who have sworn a magical oath to each other. They are much stronger together than the same people would be alone.

Each member has a role, which says how they help in a fight. One hits hard, another protects, and a third makes the others better.

The most common kind is the Covenant of the Durance. Its members share their adventures. There are also covenants for war, and courts in which people serve one powerful leader.

To join one, somebody in it has to invite you, and you choose a role in a ritual. If you want this, tell people in the game, because groups are always looking for a role that they lack.

On telnet, type covenant to see yours.

### Covenant role
Aliases: vow, vows, role, engaged, engage a vow, sword, shield, crown
Mouse-over: What your character does for their covenant in a fight, and the bonus it gives.

A covenant role is the part your character has sworn to play for their covenant. It is also called a vow. It gives bonuses that fit that part.

Every role is some mix of Sword, Shield, and Crown. Sword hurts enemies, Shield protects friends, and Crown leads and strengthens the group.

The bonuses only work while the role is engaged. In a Covenant of the Durance, that needs a scene and another member in the same room. On the web page, open the covenant and press Engage. On telnet, type covenant engage.

You can have a thread to your role as well. As it grows, the role gets stronger.

### Fighting style
Aliases: combat style, style, mitigation, evasion, barrier
Mouse-over: How your character was taught to fight, defend, and use their weapons.

A fighting style is how your character was taught to fight with magic. Some Traditions teach one, and you choose it when you make the character.

The style says how your character defends. With Mitigation, armor takes the blow. With Evasion, they are not there when it lands. With Barrier, magic stops it.

It also lists the weapons and armor that fit it. If your character fights with something else, the skill of that style does not help their roll. They can still fight.

If you are not sure what to carry, look at your style first.

### Duel
Aliases: duels, challenge, yield, yield duel, foil
Mouse-over: A fight between two characters. You can give up at any time.

A duel is a fight between two characters, and both players must agree to it. A duel against another player's character can never kill yours.

On telnet, type duel challenge <name>. The other player types duel accept or duel decline. On the web page, a message asks them to Accept or Decline.

If you have had enough, you can yield, and then you lose at once. Press Yield Duel, or type combat yield.

A game master may also offer a duel against an enemy of their own, and that one can kill. The page says so clearly, and you have to accept the risk first.

## New player guide: your first fight

Your first fight will probably be small. This takes you through it from start to end. Read a step, do it, and take your time, because the round waits for you unless it has a timer.

1. Get into the fight. If a game master puts you in, there is nothing to do. If a fight is open and you want to join, wait until the round ends. On the web page, press Join Encounter. On telnet, type `combat join`.

2. Look at the fight. On the web page, open Turn beside the scene. You see everybody's names, your health, your anima, and a map. On telnet, type `combat`, and type `position` to see where people stand.

3. Judge the enemy. On telnet, type `consider <enemy>`. On the web page, click a person's name in the scene and look for Threat.

4. Choose a place to stand. If your enemy is out of reach, move closer. On the web page, click a place on the map. On telnet, type `position <place>`.

5. Start with a Strike. On the web page, choose Strike, choose the enemy, choose your weapon, and press Strike. On telnet, type `strike <enemy> with <weapon>`.

6. Say that you are finished. On the web page, press the submit button at the bottom. On telnet, type `combat ready`. When the others have finished too, the round plays out. Read what happened. If something hit your character, write a pose about it.

7. Use magic in the second round. On the web page, choose a technique that hurts, choose the enemy, and submit. On telnet, type `cast <technique> at <enemy>`, and then `combat ready`. You will see that it does more than the Strike.

8. Make your next cast much stronger. Look at Resonances during your turn, or type `resonance kindled`. A resonance is kindled when something here has woken that feeling, and this often happens in a fight. Choose your technique, press Pull Threads, choose the thread to your Gift, and pay with the kindled resonance. Then type some points under Burn resonance and submit. On telnet, type `cast <technique> at <enemy> pull=<your Gift>:<resonance> burn=<resonance>:<points>`. If you have no points to spend, cast without the pull and earn some after the fight.

9. Look after the others. If a friend is in trouble, use your next round to help. On the web page, find Guard under Maneuvers, pick the friend, and press Guard. On telnet, type `combat interpose <name>`. If your friend is about to do something big, Rally them as well. Press Declare Rally, or type `combat rally <name>`.

10. Leave if you have to. If your health is low and nobody can help you, use Flee. On the web page, press Flee under Maneuvers. On telnet, type `combat flee`. If your character falls instead, keep writing. Other people will try to save them.

11. See how it ended. When the fight is over, the page shows whether you won and what changed. On telnet, you get the same as a message. You may have a wound, and people may remember what you did.

12. Do three things afterwards. Ask somebody to treat your wounds, or type `treat <name>` if somebody else is hurt. Write a pose about the best thing you did, and name the feeling it made stronger, so that you earn resonance. On the web page, open Context under the pose box and use Reaching for. On telnet, type `acts` to find the number, and then `pose/reach <resonance>:<number>=<your pose>`. Then do your anima ritual with a partner to get your anima back.

Next time, talk to the others before the first round and make a plan together.

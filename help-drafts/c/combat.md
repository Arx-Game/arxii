# Combat

## Start page

You fight in rounds. In each round, everybody chooses one main action. When everybody is ready, the game plays out all the actions and you read what happened. Then the next round begins.

Take your time. Think about what your character wants from this fight, and how much they would risk to get it.

You can always hit somebody with a sword or a fist, but a strong enemy will hardly notice. Against them you need magic. Cast a technique, and pull a thread to make it stronger. When that is not enough, burn resonance. A fight is very hard if you never burn any.

Bring other people. You can guard a friend or give them courage, and some of your actions combine into one bigger attack. Members of a covenant, a group sworn to fight together, are stronger beside each other.

You can also win without killing anybody. A frightened enemy runs away, and some will stop if you talk to them. You can run too.

If you lose, your character is usually knocked out. In a dangerous fight they can die, so ask the GM, the person who runs the story, how dangerous it is before you join.

If this is your first fight, read the guide below.

## Help entries

### Combat
Aliases: fight, fighting, encounter
Mouse-over: You fight in rounds. You choose one main action each round.

To fight, choose one main action each round and say you are ready. Your main action can be a cast, a Strike, or something like guarding a friend.

On the web, the Turn panel opens beside the scene when a fight starts. On telnet, type combat to see how you are doing and what you have chosen.

A GM can start a fight. A hostile cast at somebody can start one too, so check what a technique does before you aim it.

### Round
Aliases: rounds, turn, ready
Mouse-over: One step of a fight. Each person picks an action, and then the game plays them all out.

In a round, everybody chooses first. Then the game plays out all the actions, one after another.

On the web, choose your action and press Submit and mark ready under Your Turn. Some fights call it Submit declarations. On telnet, type your cast or strike, and then combat ready. Typing it a second time takes it back, so check with combat if you are not sure.

The page calls your main action the Focused Action. Guarding, scaring or talking to an enemy, and fleeing are main actions too, and they make you ready without another step. You can also move, rally a friend, or dig deep in the same round.

### Strike
Aliases: attack, hit
Mouse-over: A plain attack with your weapon or bare hands. It costs no anima.

A Strike is an attack without a technique. Use it when you want to save your anima, or when the enemy is weak.

On the web, pick Strike under Focused Action, choose a weapon and a target, and press Strike. On telnet, type strike <opponent>, or strike <opponent> with <weapon>.

You can put a weapon technique into the blow. Choose it under Enchant with, or add using <technique>. You pay its anima even if you miss.

### Magic in a fight
Aliases: combat magic, casting in combat
Mouse-over: You cast, pull, and burn in a fight as you do in a scene. It is your main action.

Cast a technique as your main action. On the web, pick it under Focused Action and choose a target. On telnet, type cast <technique> at <name>, then combat ready.

To make it stronger, press Pull Threads and choose a thread. Then you can set an amount under Burn resonance. On telnet, add pull=<thread> tier=1 and burn=<resonance>:<amount> to the cast. Tier 1 is the cheapest pull, and tier 3 is the strongest.

You can pull once each round, and each pull costs resonance and anima. See Pulling a thread and Burning resonance.

### Effort
Aliases: effort level
Mouse-over: How hard your character tries. More effort helps the roll and tires them more.

Effort is how hard your character pushes this action. High effort makes a better roll, and it costs more fatigue. Low effort saves strength, and the roll is worse.

You can leave it at medium. Raise it when one roll matters.

On the web, set Effort when you choose your action. On telnet, add effort=high to a cast.

### Fatigue
Aliases: tired, exhausted, rest
Mouse-over: How tired your character is. It grows as you act and makes rolls worse.

Your character gets tired as they act. There are three kinds: physical, social, and mental. As one fills up, rolls of that kind get worse. A character who goes on when exhausted can collapse.

Some fatigue goes away every few hours. The first sleep of a day clears all of it, but not in a fight. You can also type rest at home. That costs action points, the time your character has in a week.

On the web, see Vital Pools in the Turn panel.

### Defense
Aliases: defend, dodge, dodging, armor, toughness
Mouse-over: Your character defends without being told. You can choose how.

Your character defends on their own when an enemy attacks. A good roll means the blow misses. If it lands, their level and armor take some of the damage off.

You can choose how they dodge. On the web, look under Reactions in the Turn panel. You can pick a technique to dodge with, or let threads help when you are attacked. On telnet, type combat dodgewith <technique> to choose the technique. Type combat autopull 1 to let threads help with the cheapest pull, and combat autopull off to stop.

Magic used for defense costs anima and resonance too. Every extra dodge in a round is harder.

### Health
Aliases: hurt, damage, wounds, wound, healing
Mouse-over: How much more your character can take. Damage lowers it.

Damage lowers your character's health. When it gets low, a blow can knock them out. In a dangerous fight, a blow that does more damage than the health they have left can kill them.

A big hit also leaves a wound. Healing works on one wound at a time, and it works best early. Each healer gets one try at a wound, and no single wound heals fully that way.

To see somebody's wounds on telnet, type wounds <name>.

### Knocked out
Aliases: unconscious, knockout, dying, death, bleeding out
Mouse-over: What happens when your character falls. Most wake up. Some are dying.

A character who falls is usually knocked out. They cannot act, and they wake after a while. Healing helps them wake sooner.

A killing blow is different. First your character rolls to block it with the anima they have left. If that fails, they may be dying. They roll to hold on, and each failure brings them closer to death. A friend can type treat <name> to try to help.

Another player's character cannot kill yours in a fight. A dangerous enemy can.

### Guard
Aliases: interpose, protect, block
Mouse-over: You step in front of an attack meant for a friend.

To protect somebody, guard them. If an enemy attacks them this round, your character tries to take the blow or turn it away.

On the web, choose a friend under Maneuvers and press Guard. On telnet, type combat interpose <ally>. If you know a protective technique, add with <technique>.

Guarding is your main action, and it makes you ready, so do not type combat ready after it. If nobody attacks your friend, it costs you no fatigue.

### Rally
Aliases: encourage, inspire
Mouse-over: You give a friend courage. It strengthens them and can kindle a resonance.

When you rally a friend, their next action is better. You can also name one of their resonances, and if it works, that resonance is kindled for the fight.

On the web, use Rally an ally in the Turn panel. You can still take your main action. On telnet, type combat rally <ally>=<resonance>.

A Rally also helps a friend fight off fear or anything else that has a hold on them.

### Dig deep
Aliases: digdeep, digging deep
Mouse-over: Your character pushes for more power. It raises your intensity and costs fatigue.

Dig deep when you need more power now. Your character rolls, and a good result raises their intensity, the force of their magic.

It happens at once and is not your main action. You can do it once each round. If you name a kindled resonance, it gives you more.

On the web, press Dig deep in the Turn panel. On telnet, type combat digdeep or combat digdeep <resonance>.

It costs fatigue, but a friend's Rally can make it free.

### Morale
Aliases: demoralize, parley, taunt, talk down
Mouse-over: How much fight an enemy has left. When it runs out, they flee.

You can beat an enemy by breaking their nerve. When their morale runs low, they fight worse. When it breaks, they flee.

Demoralize an enemy to lower it. When they falter, you can parley, which means talking them down. Taunt an enemy so that they come after you and leave your friend alone.

On the web, open the menu on an enemy under Combatants. On telnet, type combat demoralize <opponent>, combat parley <opponent>, or combat taunt <opponent>.

Creatures without a mind are hard to frighten, but it can be done.

### Wind-up
Aliases: windup, big attack, telegraph
Mouse-over: A big enemy attack that you can see coming a round or more before it lands.

When an enemy winds up, they begin a heavy attack that lands in a later round. The page shows how long you have.

You can do three things about it. Attack the enemy, because good hits weaken the blow. Guard the friend it is aimed at. Or move away, if it covers a place.

On the web, look at Wind-ups in the Turn panel. The Guard and Strike buttons are beside it.

### Moving
Aliases: move, position, positions, range
Mouse-over: Your character moves to reach an enemy, or to get out of the way.

A fight has places in it, such as a doorway or a balcony. If a target is out of reach, move closer.

You can move and still take your main action. You have a limited number of steps each round.

On the web, use the map or press a place under Move. The target list says how far away each enemy is.

### Clash
Aliases: clashes, clash of wills
Mouse-over: A contest of power against one strong enemy. It lasts several rounds.

In a clash, your side and one strong enemy push their magic against each other. It can start when their magic and yours are alike. The page shows a bar. Good rolls move it your way, and your side wins when it reaches your end.

To take part, choose a technique to push with. You can still take your main action. On the web, use Clash Contributions in the Turn panel. On telnet, use the clash command. Type help clash for how.

Pulling a thread and burning resonance help here as they do in a cast.

### Combo
Aliases: combos, round combo
Mouse-over: Two or more people's actions in one round that become one bigger attack.

A combo happens when the right actions come together in the same round. For example, one of you casts fire while another strikes.

On the web, Combo Upgrades in the Turn panel shows which combos are ready. If you know a combo, it also shows which actions it still needs. On telnet, type combat combos to see them, and combat combo <combo> to use one.

Talk to each other before you press ready.

### Break Free
Aliases: breakfree, compelled, charmed
Mouse-over: How your character fights off something that has a hold on them.

Some magic and some fears take hold of your character and push them to act in a certain way. Break Free is how they fight it.

On the web, press Break Free beside the condition. On telnet, type breakfree. If more than one thing has a hold on them, add its name.

Friends make this easier. Ask somebody to rally your character.

### Flee
Aliases: run, escape, retreat, yield, surrender
Mouse-over: Leaving a fight before it ends. It takes a roll.

To get away, flee. Your character tries at the end of the round. If the roll fails, they are still in the fight and you can try again.

On the web, press Flee under Maneuvers. On telnet, type combat flee.

In a duel against another player's character, you can yield. You lose at once, and the fight is over. Type combat yield.

It is fine to run. Your character lives and can try again later.

### Danger
Aliases: risk, risk level, consider, lethal
Mouse-over: How badly a fight can go. Check it before you join.

Each fight has a risk level. The lowest is low and the highest is lethal. The higher it is, the more you can lose. If nobody has told you, ask the GM before you join.

To judge one enemy, use consider <opponent> on telnet. Your character looks them over and tells you how strong they seem. Their guess can be wrong, and the text does not tell you when it is.

Learn in safe fights first. Later you will want dangerous ones, because they earn Legend. That is your character's fame for great deeds, and a level may ask for it.

### Covenant
Aliases: covenants, oath
Mouse-over: A group sworn by magic to stand together. Each member has a role in a fight.

A covenant is a group of characters who swore a magical oath. Its members are stronger when they fight side by side.

You join by a ritual. A member invites your character, and you choose a role. Your role is also called your vow.

On the web, open Ties on your character sheet and press your role under Covenant. On telnet, type covenant.

Look for one early. It gives you people to play with, and most of what a vow does needs them beside you.

### Vow
Aliases: vows, covenant role, sword, shield, crown, engage
Mouse-over: Your role in a covenant. It makes you better at one part of a fight.

Your vow says what your character does for the others. A Sword attacks, a Shield protects, and a Crown leads and supports. Many vows are a mix.

A vow works only while it is engaged. In most covenants you need a scene, and another member there with you. The game often engages it for you. If not, press Engage on the covenant's page, or type covenant engage.

You can weave a thread to your vow and pull it in a fight.

Before you swear, type sphinx <vow>. It says how well your techniques suit that vow. You can still choose that vow if the answer is poor.

### Duel
Aliases: duels, challenge
Mouse-over: A fight between two players' characters that both agreed to. Nobody can die in it.

A duel is a fight between two players' characters. One challenges, and the other must accept.

It is played like any other fight. You can yield at any time.

On telnet, type duel to see your challenges. Type help duel for the rest.

A duel is a good place to learn. Ask a friend to fight one with you.

## New player guide

Take a friend into a fight with a low risk level. Ask a GM for one, or fight a duel with your friend. The steps are the same, except that in a duel you have nobody to guard.

1. Get ready before it starts. Look at your anima, your health, and your resonance. If you have no resonance yet, read the magic guide first. On the web, your sheet has them under Magic and Physical. On telnet, type sheet/magic.

2. Join. If the fight is open and you are not in it, press Join Encounter in the Turn panel. On telnet, type combat join.

3. See who is here. On the web, Combatants lists friends and enemies. Vital Pools has your health, anima, and fatigue. On telnet, type combat. To judge an enemy, type consider <opponent>.

4. Make a plain attack in the first round. On the web, pick Strike under Focused Action, choose the enemy, and press Strike. On telnet, type strike <opponent>. If the enemy is out of reach, press a place under Move first.

5. Say you are ready. On the web, press Submit and mark ready under Your Turn. On telnet, type combat ready. When everybody is ready, the round happens. Read what it says about you. Your character defended without being asked.

6. Use magic in the second round. On the web, pick a technique under Focused Action and choose the enemy. On telnet, type cast <technique> at <opponent>. Say you are ready again. Compare it with your Strike.

7. Help your friend in the third round. On the web, choose them under Maneuvers and press Guard. On telnet, type combat interpose <ally>. Guarding makes you ready at once. If nobody attacks them, nothing happens, and that is fine.

8. Hit hard in the fourth round. On the web, pick your technique, press Pull Threads, choose a thread and a tier, and press Select Pull. Then set an amount under Burn resonance. On telnet, type cast <technique> at <opponent> pull=<thread> tier=1 burn=<resonance>:<amount>. Say you are ready. Compare the result with round two.

9. Check whether something is kindled. On the web, look at Resonances in the Turn panel. On telnet, type resonance kindled. A fight often kindles something. Pay for your next pull with that resonance, and it gives you more. On the web, pick it under Pay with. On telnet, add pull=<thread>:<resonance> tier=1 to your cast.

10. Leave if it goes badly. When your health is low, press Flee, or type combat flee. In a duel, type combat yield. Tell your friend before you go, so that nobody is left alone.

11. Finish. The fight ends when one side is beaten or gone. On the web you see the result and a button that says Return to Scene.

12. Play what comes after. Write a pose about how the fight left your character feeling. Open Context, switch on Reaching for, and mark something you did in the fight. On telnet, type acts, then pose/reach <resonance>:<act number>=<text>. You earn back resonance for the next fight.

Next, find a covenant. It gives you people to fight beside and a role among them.

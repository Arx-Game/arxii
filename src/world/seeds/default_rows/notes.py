"""What the page says beside a group whose rows change play as soon as they exist (#5640)."""

from __future__ import annotations

#: Group name to one plain sentence. A group that changes nothing in play until staff link its
#: rows to something has no entry.
GROUP_NOTES: dict[str, str] = {
    "Kindling": "More situations in play set a character's resonances alight.",
    "Moment kindling": (
        "Clear moments, such as a clue found or a goal completed, kindle a Primal resonance by "
        "themselves."
    ),
    "Thread perk points": "Every thread gets perk points for its level.",
    "Combat skills": "Ranged, thrown and unarmed attacks add their own skill to the roll.",
    "Sineating": "A Sineater rolls to eat another character's corruption.",
    "Bonus rolls": "Every resonance gain and every thread pull rolls for a bonus.",
    "Weekly marks": "After the first 25 resonance from marks in a week, further marks pay less.",
    "Strain": (
        "A character who stokes a cast rolls Strain, and a poor roll reaches less of it. Giving "
        "in to Fury adds intensity for the control it costs."
    ),
    "Holds": (
        "A charmed or calmed character may break free when the one holding them attacks, and "
        "Settle appears as a social action."
    ),
    "Audere Majora thresholds": (
        "Characters at levels 5, 10, 15 and 20 can cross. Its two texts read PLACEHOLDER to "
        "players until they are written."
    ),
    "Charged places": "Resisting a charged place takes a roll and costs 2 mental fatigue.",
    "Organization threads": "A thread to an organization adds 3 intensity.",
    "Capability curve": "A capability grows with the power behind it instead of adding flatly.",
    "Named conditions": "Mounting, unhorsing, Shield Another and companion wounds start to work.",
    "Sanctum and room size": "Characters can found a Sanctum, and new rooms get a size.",
    "Fight results": (
        "A mission or a story takes its result from how its fight ended. Battles are read as "
        "if the player characters attacked."
    ),
    "Compulsion": "Corruption can lay a compulsion on a character.",
    "Place conditions": "A place charged with the opposite affinity weakens or harms a character.",
    "Audere conditions": "Audere and Audere Majora put off a death until the fight ends.",
    "Penalties on existing conditions": (
        "Embarrassed, Humiliated, Shamed, Angry, Intoxicated, Dusted and Hazed lower some of "
        "the character's checks. Shocked lowers their Lightning resistance, and Dismay slows "
        "how fast their mental fatigue recovers."
    ),
    "Soulfray stage pools": "Casting while Soulfray is high can draw a consequence at every stage.",
    "Taunt": (
        "Players can use Taunt, and a successful Taunt or Intimidate leaves a condition that "
        "reads PLACEHOLDER until it is renamed."
    ),
    "Calm": "Restore to Sense lifts Berserk and the conditions Taunt and Intimidate leave.",
    "Surges": (
        "In a fight that has an escalation curve, characters can dig deep, a Rally raises the "
        "ally's intensity, and a taunt or a hurt ally can raise the character's own."
    ),
    "Berserk": (
        "A Berserk character is driven to attack and rolls to do anything else in a fight. "
        "Fleeing and parleying are harder. Outside a fight, a moon-bound character who is Berserk "
        "attacks an NPC in the scene."
    ),
    "Unsettled auras": (
        "A character whose aura has grown past who they are rolls to keep focus on each cast. A "
        "failed roll makes their casts harder until the scene ends."
    ),
    "Settling rite": (
        "Players can perform the settling rite. Its name reads PLACEHOLDER until it is written."
    ),
    "Retuning rite": (
        "Players can move a thread to another resonance. The rite's name reads PLACEHOLDER until "
        "it is written."
    ),
    "Intensity tiers": "Casting at higher intensity no longer lowers control.",
    "Flee results": "A flee roll can draw one of its three results.",
    "Makeover consent": "Players are asked before another character restyles theirs.",
    "Looking": "Looking closely at a character can reveal their hidden details.",
    "Worship awards": "Rites, sacrifices and interventions pay and cost favor.",
    "Level 2": "Reaching level 2 takes 50 Legend and 50 XP.",
    "Kindled strengths": "Each kindled strength raises pulls, gains and casts.",
    "Affinity numbers": (
        "Each resonance gain costs 1 fatigue. An Abyssal pull or kindled cast is worth at least "
        "110 percent. Celestial gains slow down as other affinities fill the character's aura."
    ),
    "Eternal youth": "Elves and vampires stop aging in appearance.",
    "Academy lessons": "Academy lessons teach with a bonus of 5.",
    "Charge steps": "Each step of charge makes a place harder to resist and more harmful.",
    "Factory leftovers": (
        "Soulfray, Tether Strain, Soul Tether Active and the two corruptions stay until they "
        "are cured, instead of ending after three rounds."
    ),
}

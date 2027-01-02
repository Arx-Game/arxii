"""What the page says beside a group whose rows change play as soon as they exist (#5640)."""

from __future__ import annotations

#: Group name to one plain sentence. A group that changes nothing in play until staff link its
#: rows to something has no entry.
GROUP_NOTES: dict[str, str] = {
    "Thread rites": (
        "Characters can weave and imbue threads. Both rites read PLACEHOLDER until they are "
        "written."
    ),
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
    "Escalation curves": (
        "Boss fights and fights that decide a story climb faster. A fight that decides a "
        "bigger part of the story climbs higher."
    ),
    "Surges": (
        "In a fight that has an escalation curve, characters can dig deep, a Rally raises the "
        "ally's intensity, and a taunt or a hurt ally can raise the character's own."
    ),
    "Berserk": (
        "A Berserk character is driven to attack and rolls to do anything else in a fight. "
        "Fleeing and parleying are harder."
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
    "Sunlight and hunger": (
        "A new vampire is harmed by sunlight, and a new dhampir or Nox'alfar sickened by it. "
        "Vampires and dhampirs must feed: "
        "rest no longer restores their anima, and hunger takes 1 a week. The names read "
        "PLACEHOLDER until they are written."
    ),
    "The Lycan's moon": (
        "Under a strong moon, a new lycan below level 6 rolls to stay in control. A failure "
        "brings on Berserk and the battle form for 3 rounds. The names read PLACEHOLDER until "
        "they are written."
    ),
    "NPC social actions": (
        "An NPC can use social actions on a player character, who rolls Composure to resist."
    ),
    "Covenant levels": "A covenant gains levels from the Legend its members earn, up to level 10.",
    "Honored deeds": (
        "A character can spend a Golden Hare to honor a deed, and a great enough deed grants a "
        "title."
    ),
    "Standoffs": (
        "A fight set to open as a standoff can be talked down before it starts. The approaches, "
        "the terms and the two conditions read PLACEHOLDER until they are named."
    ),
    "Conjured walls": (
        "A technique can raise a wall, and a character can climb it with Athletics. The climb "
        "reads PLACEHOLDER until it is named."
    ),
    "Companion defeat": (
        "A companion beaten in an Extreme or Lethal fight has 1 chance in 6 to die and 3 in 6 to "
        "be Savaged."
    ),
    "Level in magic": "Each character level and each technique level adds 1 power to a cast.",
    "Layered species": (
        "A player who picks Vampire also picks the species they were before, which is Human for "
        "the Peerage of Ariwn. A dhampir takes a family slot with a vampire parent."
    ),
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
    "Anima pools": (
        "Maximum anima grows far more steeply with level. This group belongs with Anima ritual "
        "percentages and Anima against lethal damage."
    ),
    "Anima ritual percentages": (
        "The anima ritual restores a share of maximum anima, a success restoring half of it, and "
        "easing 1 point of Soulfray costs 8 anima of that share. This group belongs with Anima "
        "pools and Anima against lethal damage."
    ),
    "Anima against lethal damage": (
        "Characters spend anima to block damage that would kill them. This group belongs with "
        "Anima pools and Anima ritual percentages."
    ),
    "Factory leftovers": (
        "Soulfray, Tether Strain, Soul Tether Active and the two corruptions stay until they "
        "are cured, instead of ending after three rounds."
    ),
    "Relationship tiers": (
        "A deep enough relationship can move up to one of four tiers. The names read PLACEHOLDER "
        "until they are written."
    ),
    "Fighting styles": (
        "Eleven fighting styles that every Tradition teaches. New characters can pick them in "
        "creation at once. A vow gives nothing at all to a character whose style does not list "
        "it. Which vows each style starts with is a suggestion, so check the ticks. A tick you "
        "take off stays off, and a Tradition or vow added later is ticked by the next press."
    ),
    "Vow bonuses": (
        "Eight vows get their strength in defense and offense, and the Lifeward in healing. It "
        "counts from the day a vow is sworn. The sizes are suggestions."
    ),
    "Starter techniques": (
        "Every Gift gets an offense, a defense and a utility on each Path, which new characters "
        "can take at once. Each is named PLACEHOLDER and what it is until it is written."
    ),
    "Tradition fit": (
        "A character who had training gets extra points for magic skills when their Tradition "
        "favors their Gift or their affinity."
    ),
    "Tradition training": (
        "Creation asks how much training a character had, and each rank gives 20 points for magic "
        "skills. A character nobody taught takes the Unbound drawback and the creation points it "
        "pays. The lines read PLACEHOLDER until they are written."
    ),
    "Unseen casting": "Only those who roll well enough notice a Susurration cast.",
    "Claws and fangs": (
        "A new Khati, Leoi, Cinderi, Lycan or Vampire has claws or fangs they cannot drop. The "
        "names read PLACEHOLDER until they are written."
    ),
    "Parasol and hooded cloak": (
        "A new vampire, dhampir or Nox'alfar starts out holding a black parasol and wearing a "
        "black hooded cloak against the sun. Their descriptions read PLACEHOLDER until they are "
        "written."
    ),
    "Front-line vow": (
        "Players can swear a new vow that deals damage at the front. Its name reads PLACEHOLDER "
        "until it is written."
    ),
    "Vow specialties": (
        "Seven vows give more power to the kinds of cast they are known for, such as strikes or "
        "wards."
    ),
    "Vow perks": (
        "Seven vow perks change, and five vows gain a perk or an effect. A new perk announces "
        "itself as PLACEHOLDER until its line is written."
    ),
    "Vow picks": (
        "Vow holders can spend perk points on twenty-one picks. The names read PLACEHOLDER until "
        "they are written."
    ),
    "Creation wording": (
        'Two headings in creation lose the word "Your". The label of the Feedback button '
        "becomes a row staff can reword, or blank to take the button away."
    ),
    "Harmful conditions": (
        "Sixteen conditions, such as Prone and Shamed, show in red as harm instead of in green."
    ),
    "Ceremony Rites": (
        "Leading a ceremony is a Faith roll instead of a Social roll, so bonuses and penalties to "
        "Social rolls stop applying to it."
    ),
    "Stored difficulty levels": (
        "Rolls to stay conscious, survive, avoid a wound, wake up, flee and resist a dream each "
        "get one level easier."
    ),
    "Card effects": (
        "Center of Attention starts to make hiding harder, and Attractive gives 5 allure for each "
        "rank."
    ),
    "Renamed skills": "Crafters read Incantation and Fascination by their present names.",
}

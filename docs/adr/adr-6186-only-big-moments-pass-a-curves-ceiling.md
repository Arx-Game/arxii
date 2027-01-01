# ADR-6186: Only big moments take a fight past its curve's ceiling

ADR-6175 gave each `EscalationCurve` a tick box, `can_peak`. A fight on a ticked curve reached what an Audere asks for by lasting long enough, and no other fight ever could. The owner ruled on 2026-12-31 to "have them cap or peak at specific values but then have these dramatic modifiers be able to push them past the threshold", so that when "someone died, that could unlock it". They added: "It should only be for big things".

Each curve now has a `ceiling`. Rounds, knockouts, hated foes, high stakes and boss moments stop there. `BIG_KINDS` always count in full and raise the ceiling by as much for the rest of the fight: a blow that could kill a character, a character starting to bleed out, and a GM's dramatic beat. A knockout and a killing blow used to be one surge kind, so a character knocked out first could not be struck down later. They are two kinds now. A non-lethal story still stops one short of the peak.

ADR-6175 rejected a ceiling on each curve because it would have to follow the Audere threshold by hand. That still holds: staff who move the threshold must look at the ceilings too. We accept it, because the ceiling is now how staff say how much has to go wrong in each kind of fight. We rejected storing the raised ceiling on the fight, since the surge records already hold what each big moment added.

The big moments are kept from adding up by repetition. A character who is struck down and bleeds out counts for the bigger of the two, whichever comes first. A fight has one GM's beat, whoever it is about, so a few small nudges cannot reach the peak. The owner approved both on 2026-12-31, and wants GMs to have more say over dramatic moments later.

> Status: accepted · Source: issue #6186 and the owner's rulings of 2026-12-31 · Amends ADR-6175 on which fights can peak · Verify against `raise_intensity` and `BIG_KINDS` in `src/world/combat/escalation.py`

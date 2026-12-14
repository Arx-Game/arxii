"""Player lines for presence and concealment (#3288, #5534).

Concealment hides who, never that (ADR-0228, ADR-5534): each line here says someone is
present and never who. ``PLACEHOLDER`` lines await the owner's wording.
"""

#: The room's line when a hidden character arrives (any concealment, any kind of move).
UNSEEN_ARRIVAL_LINE = "PLACEHOLDER An unseen presence arrived, stealthily avoiding notice."

#: The sneaker's own line when they arrive still hidden.
SLIP_IN_LINE = "PLACEHOLDER You slip in, keeping to the shadows."

#: The telnet room text's standing marker while anyone hidden is present: the twin of the
#: web panel's "Unseen presence" row, worded as that row's report dialog words it.
UNSEEN_PRESENCE_MARKER = "Someone here is hidden."

#: The hider's confirmation after letting someone see them; ``{name}`` is that person.
REVEALED_TO_LINE = "PLACEHOLDER {name} can see you now."

#: What the person let in is told; ``{name}`` is the hider as that person sees them.
REVEALED_BY_LINE = "PLACEHOLDER {name} lets you see them."

#: Refusal when the would-be revealer is not hidden (the existing unsneak refusal).
NOT_HIDING_MESSAGE = "You aren't hiding."

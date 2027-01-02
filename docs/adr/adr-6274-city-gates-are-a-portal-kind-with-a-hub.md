# ADR-6274: City gates are a portal kind any Gifted character can use, with Arx as the hub

Each starting city has a gate to Arx, and any Gifted character travels by it for 1 anima
(#6274). The gates reuse `PortalAnchorKind`, with two nullable columns: `gifted_anima_cost`
opens a kind to every Gifted character, and `hub_room` makes that room one end of every trip.
The maintainer ruled that the cities never had gates to each other and that the gates are the
only mass magical travel in the world; other magical travel is personal and more dangerous. So
the hub is a rule the service enforces, not a habit of whoever places the anchors, and
`hub_room` is PROTECT because losing it would join every city to every other. Players cannot
install or dissolve an anchor of an open kind. The gates to Arx always existed and lay inactive
because the Shroud blocked every portal to Arx; they woke when it fell. A city may have several
gates to Arx while Arx leads back to one of them, so an extra gate has `is_network_open` off and
only leads out, even for someone who holds its room. Two ideas were turned down. Giving every
character a hidden travel technique needs a backfill and a step in character creation, and
shows a technique nobody chose. Leading from every gate to every gate is less code and breaks
the canon.

> Status: accepted · Source: issue #6274 · Related: ADR-0121 (portal anchors), ADR-6062 (travel never walks)

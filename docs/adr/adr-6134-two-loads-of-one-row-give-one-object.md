# Two loads of one row give one object

Evennia's identity map (ADR-0008) looks for a row in memory, builds it when it is missing, and then
stores it. Web requests run in threads, so two of them can both miss and each keep an object of its
own. A scene is remembered on the room object, and a character who held the other copy of the room
acted outside the scene: her rolls were saved without it and nobody saw them. When the game starts,
`keep_one_copy_of_each_row` (`src/core/identity_map.py`) replaces `SharedMemoryModelBase.__call__`
with a version that stores the row through `dict.setdefault`. That is one step for every thread, so
the first stored object is the only one, and `at_init` runs for that one alone. A lock around the
load was not chosen, because loading a row loads others and two threads could wait for each other.
Evennia itself was not changed, because every update of it would then have to carry the change; the
price is that `_the_one_copy` has to be compared with `SharedMemoryModelBase.__call__` whenever
Evennia is updated. A loser's object is dropped, so nothing may keep a reference to a row from its
`__init__`.

> Status: accepted · Source: issue #6134 · Extends ADR-0008

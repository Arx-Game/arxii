# ADR-6062: Directions show the way, and the player takes every step

The game used to walk a character to a room by itself, one exit every second and a half (#2163). On 2026-12-28 the owner ruled that out: "someone could see something, want to pose, and it walks right by them. I don't care if someone spams their way through rooms, but I do care a lot about players having unintended results due to our code". So a player asks for directions, the page marks the next exit, telnet names it, and only taking an exit moves the character. A long walk now costs the player a press for each room. We accept that, because every one of those presses is a chance to stop for a scene.

We rejected a walk that pauses when it meets people. The code would be guessing which rooms the player cares about, and a wrong guess is the same unintended result. We rejected keeping the walk as an option beside directions for the same reason. A portal still moves a character at once, and following somebody still brings the follower along, because the player chose each of those for that one move or that one person.

> Status: accepted · Source: issue #6062 and the owner's ruling of 2026-12-28 · Verify against `follow_directions` in `src/world/areas/directions.py` and `TravelAction` in `src/actions/definitions/movement.py`

# Help draft C

These are the shortest entries that still answer the question a player has in the middle of a scene.

Read magic first, then combat, then progression. Combat uses pulling, burning, and kindling without explaining them again.

In magic, the order follows what a player does. They cast, so technique, casting, and anima come first. Next is what they chose: Path and Gift. Then comes what they earn and spend: resonance, threads, pulling, kindling, and burning. The costs come after the power, because a new player meets them later.

Facts in the documents that the code contradicts:

- docs/systems/magic.md says that a level gained in the Ritual of the Durance costs no XP. The rite refuses a character whose XP unlock has not been bought.
- The same section says that the rite cannot be done on telnet. `durance convene` and `ritual join` do it.
- docs/systems/progression.md writes `progression unlock language=<id>`. The command takes the name with no equals sign.

Two fresh reviewers read each file, and I repaired it after each reading.

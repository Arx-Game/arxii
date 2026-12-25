# Draft D

Each set begins with what a player wants to do in a scene, such as saving a friend or winning a hopeless fight, and shows what lets them do it. So the order runs from acting, to earning, to growing, to who the character is, to what other people carry for them. Path, Gift, and Durance come after casting, because a player already chose them.

Facts in the repository that the code contradicts:

- `magic.md` says a level inside a tier costs no XP. The ritual refuses until the level is bought.
- A comment in `YourTurn.tsx` says Cover takes hits. It only helps an ally flee.

Things to know before loading these:

- Resonance chosen at creation cannot be spent, so a first pull needs earned resonance.
- On telnet, a command hides a help entry of the same name, such as Resonance, Durance, or Combat. Each of those entries has an alias that still reaches it.
- `nominate pose=` wants a number that telnet does not show.
- No main menu links to `/rituals` or `/covenants`, so the entries give the address.

Fresh reviewers read every file twice.

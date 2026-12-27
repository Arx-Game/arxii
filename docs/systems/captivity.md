# Captivity: held characters and ransom (#931)

A character can be captured and held, then freed by escape, rescue, ransom or release. Code:
`src/world/captivity/`.

## Model

- `Captivity`: the captive's sheet, the captor organization, the status (`CaptivityStatus`), and
  where they are held: `cell` (an instanced room, shared by a captured party) or `holding_room`
  (a persistent room such as a ship's Brig). One `HELD` row per captive.
- `CaptivityConfig`: the singleton default cell text, rescue clue and mission templates. A
  capture effect may override each one (`resolve_capture_setup`).

## Loops

- `capture_character` / `capture_party` put the captive inside and set their lifecycle to
  captured. Capture consequence effects and justice sentences call the first.
- `resolve_captivity` ends it, sends the captive home and closes an empty cell.
  `rescue_captive` and `escape_captivity` are its consequence-effect verbs.
- The rescue clue is described in
  [investigation_and_discovery.md](investigation_and_discovery.md).

## Ransom is a project (#1500)

`demand_ransom_project` opens a `RANSOM` project for a held captive. Anyone may
`project/donate` to it, and full funding frees the captive at once (`resolve_ransom_project`).
It is the only ransom route. The default sum is a flat floor (`default_ransom_amount`).

A demand is raised by staff with telnet `gm ransom` (`DemandRansomAction`), or by a GM or staff
with `POST /api/gm/demand-ransom/`. See [projects.md](projects.md).

Looking at a room that holds captives shows a red out-of-character banner naming each by the
face they present
([ADR-0213](../adr/0213-examine-time-extras-render-at-the-lookaction-seam.md)).

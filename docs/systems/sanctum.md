# Sanctum (#669)

A consecrated room that grows one resonance for the characters who weave threads into it. A
Sanctum is `PERSONAL` (a persona's own home) or `COVENANT` (a covenant's sacred ground). It is a
[room feature](room-features.md); its thread rules are in [magic.md](magic.md).

**Code:** `src/world/magic/models/sanctum.py`, `src/world/magic/services/sanctum*.py`,
`src/actions/definitions/sanctum.py`.

## Life of a Sanctum

- **Founding** is the Ritual of Sanctification (`perform_sanctification`): the leader stands in a
  room with no feature, holds the right over it, and rolls the ritual check. A failed roll founds
  nothing. A character can found one personal Sanctum at a time. A dissolved Sanctum keeps the
  room's feature row, so that room cannot be sanctified again.
- **Components.** The ritual consumes a touchstone and reagents. Telnet `sanctum install` offers
  everything carried; the web install names the items.
- **Income** is not stored on the Sanctum. The daily `sanctum.resonance_generation_tick` adds it
  to one `SanctumPendingPayout` per weaver, capped at `SANCTUM_PENDING_PAYOUT_CAP`
  (formula in `sanctum_cron.py`). A dormant Sanctum pays nothing. The tick tests this with
  `_sanctum_is_dormant` in `sanctum_cron.py`. `sanctum_state.sanctum_is_dormant` is the copy for
  UI and API callers, so change both together.
- **Absorb.** A weaver standing in the room drains their pool into their resonance
  (`absorb_sanctum_pool`).
- **Dissolution** (`perform_dissolution`) is a check in the room. The result's tier sets how much
  Homecoming resonance comes back (`SanctumDissolutionRecoveryAward`), and someone other than the
  founder rolls against a harder authored level. It retires the Sanctum's threads and soft-deletes
  the feature.

## API

`SanctumViewSet`, `/api/magic/sanctums/`: list and detail with the viewer's pending amounts, plus
`install`, `homecoming`, `purging`, `weave`, `sever`, `dissolve` and `absorb`.

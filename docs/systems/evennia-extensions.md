# Evennia extensions

`evennia_extensions` adds Arx data and services beside Evennia's own models, so that no
library code is changed: account data (`PlayerData`), stored images, description writers and
the kept-list property the identity map needs.

**Code:** `src/evennia_extensions/` (folder guide: `src/evennia_extensions/CLAUDE.md`)

## Images

`Media` is the one model for both player uploads and staff art (ADR-0146). The role is read
from the owner, never from a flag:

- A player's upload has `player_data` set and no `slug`.
- Staff art has no `player_data` and a unique `slug`, so the content repo can name it.
  `CodexEntry.art`, `StartingArea.crest_art` and `Beginnings.art` point at such rows.

`PageBackground` maps one named page slot (homepage, roster, character creation stage, game
client) to a `Media` row. A slot with no art falls back to the web client's gradient.
`GET /api/backgrounds/` returns the slots and is open to anyone.

### Upload limits

`enforce_player_media_limits` (`world/roster/services/gallery_services.py`) is the one check
every stored player file goes through, a new upload or a copy:

- A file larger than `settings.MAX_PLAYER_MEDIA_FILE_BYTES` is refused.
- So is a file that would take the sum of the player's `Media.file_size_bytes` past
  `PlayerData.media_quota_bytes`. A row with no size counts as 0.
- Staff accounts are exempt from both.

A new row takes its quota from `settings.DEFAULT_PLAYER_MEDIA_QUOTA_BYTES`; changing the
setting later leaves existing rows alone. An upload holds `lock_player_media` over the check,
the upload and the new row, so two uploads at once cannot both pass. The upload endpoint's
serializer also applies the per-file limit before the service is called (see `roster.md`).

## Kept lists on identity-mapped models

`PrunedCachedProperty` (`cached_property.py`) is the only sanctioned `to_attr` target for a
`Prefetch` onto a `SharedMemoryModel`. The rules, including who must drop a list after a
write, are in `src/evennia_extensions/CACHED_PROPERTY_STANDARD.md` and ADR-0298.
`fill_cold_lists` fills one kept list on many owners in one query.

Every `ArxSharedMemoryModel` also drops the lists a plain `prefetch_related` keeps, and the
parent's side of a one-to-one, when a row in them is written or deleted. A list that is simply a
parent's rows needs nothing declared. What it does not reach (raw SQL among others) is in the
docstring of `src/core/prefetched_lists.py`, with ADR-5771.

## Related

- Description writers and the staff full restart (`request_reboot`, ADR-0318): the folder
  guide.
- MFA secrets at rest (`mfa_adapter.py`, ADR-0267): the folder guide.

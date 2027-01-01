# Player Submissions & Staff Inbox

How a player tells staff something, and the one inbox where staff triage it.

**Source:** `src/world/player_submissions/`, `src/world/staff_inbox/`

---

## Models (`world.player_submissions.models`)

| Model | What it is |
|-------|------------|
| `PlayerFeedback` | Feedback from a player. The persona is empty for a player who has no character (#6180); `creation_stage` is the character creation step the note is about, if any |
| `BugReport` | A player's bug report |
| `PlayerReport` | A conduct report, anchored on the persona each side wore |
| `SystemErrorReport` | A runtime error the game captured itself (#1164), one row per `signature` with an `occurrence_count` |
| `Petition` | Emergency-only structured contact (#2288). One OPEN petition per account |
| `SubmitterStanding` | Per-account track record: `actioned_count`, `dismissed_count`, `ignored_count` and the `is_ignored` bit |
| `CheckProposal` | A proposed new check type (#3295, see [checks.md](checks.md)) |

`PetitionCategory` is UNFAIR_DEATH, SCENE_CONDUCT_EMERGENCY, STUCK_UNPLAYABLE or
OTHER_EMERGENCY. The first and third need a character attached, the second a scene.

## Services (`world.player_submissions.services`)

- `run_safely(label, fn, actor=)` and `report_error` are the error-capture boundary: a
  best-effort step that fails is recorded as a `SystemErrorReport` and the actor is told,
  never silently suppressed.
- `submit_petition`, `resolve_petition`, `set_ignored`.
- `record_resolution` stamps `SubmitterStanding` when staff close a petition as reviewed or
  dismissed. `PlayerFeedbackViewSet.perform_update` stamps the same counters for feedback.
- `sender_context` and `kudos_total_for` give the sender columns shown in triage.

Staff can file a public GitHub issue from a bug report or a captured error
(`github_issues.py`). Nothing files by itself.

## API (`/api/player-submissions/`)

`feedback/`, `bug-reports/`, `player-reports/`, `system-errors/`, `check-proposals/`,
`petitions/`. Any signed-in player creates in all of these except `system-errors/`, which only the game
writes (`report_error`) and only staff can read or triage. Staff list and triage the rest. A
player can also list and read their own petitions.

- A player report names the reported face by `reported_persona_name`, or by
  `reported_persona`, the id a look window's Report link carries (#5403).
  `player-reports/hidden-presence/` reports an unseen presence in the room without telling
  the reporter who it is (#3288).
- A petitioner sees their own petitions and staff see all. Staff `resolve` (REVIEWED or
  DISMISSED) and `ignore-sender`. The ignore bit is never shown to the sender.

## Staff inbox (`world.staff_inbox`, `/api/staff-inbox/`, staff only)

`get_staff_inbox(include_ignored)` gathers the open items of every source into
`InboxItem` rows: the submissions above, pending character and GM applications and GM catalog
suggestions, and players' check proposals. Petitions from an ignored sender are left out unless `include_ignored` is set.
Only petitions are filtered that way. The endpoint picks the asked `categories` out of that list,
and its reply's `category_counts` holds the open count of every category across the whole
inbox, so each filter on the page can show its count. `accounts/<id>/history/`
(`get_account_submission_history`) is the per-account drill-down.

## Urgent alerts on Discord (`world.staff_inbox.alerts`, #6242)

`alert_staff(text, path)` posts one line and the address of a staff page to the channel whose
webhook is in `STAFF_ALERT_DISCORD_WEBHOOK` (empty means no alerts). It waits on the network, so
only web requests call it. A failure is logged and the player's request still succeeds.

| What happened | What the line says |
|---|---|
| A new, resubmitted (at most every ten minutes each) or roster character application | The character's name |
| An emergency petition, unless staff ignore the sender | That there is one, and no name |
| A player report, hidden presence included | That there is one, and no name |

## Web and telnet

- Every step of character creation has a Feedback button at its foot (`StepFeedback`, #6180).
  Its label is the `CGExplanation` row `feedback_link`. A blank row takes the button away;
  with no row it reads "Feedback". Staff read the step on `/staff/feedback` and filter by it.
- Players file a petition at `/petition` (`PetitionPage`), linked from the Profile menu.
- Staff resolve one at `/staff/petitions/:id` (`StaffPetitionDetailPage`). `StaffInboxPage`
  shows the sender's kudos and track record, sorts by kudos and can reveal ignored senders;
  those two controls show only while petitions are in view.
- `StaffInboxPage` (`/staff/inbox`) shows one category at a time, or All, chosen by clicking
  it and kept in the address as `?category=<value>`. A catalog suggestion opens on its Django
  admin page; a check proposal has no review page yet, so its row opens nothing.
  `InboxItemLink` picks the link.
- Every staff page with a title opens with `StaffPageHeader` (the Atlas and the Almanach are
  full-screen tools with no title row and do not): a `StudioBreadcrumb` trail up, a Back arrow
  beside the title (the previous page in the tab, read from React Router's entry number
  `history.state.idx`, which a filter's replace keeps; the trail's last step when the page was
  opened directly), buttons at the right of the title (`actions`), and `ApplicationsAlert`, a red alert while any character application
  waits (`useWaitingApplicationCount`: new characters submitted or claimed and not yet
  decided, plus pending roster applications; a claimed one keeps counting, so one a reviewer
  took and left keeps the alert up, and one sent back for revisions waits on its player and
  does not count). The header's Staff link carries the same count in red.
- `/staff/applications` (`StaffApplicationsPage`) lists new characters' and roster characters'
  applications together under one status filter kept as `?status=`. It opens on **In progress**:
  new characters submitted, in review or sent back for revisions (`?status__in=` on the
  applications endpoint) and pending roster applications, each row showing its status and who
  claimed it. The other filters are Approved, Denied, Withdrawn and All (the roster queue's
  `?all=true`, since a roster list with no status means pending only). Both lists page. On a review, the
  character's name opens the waiting sheet (`/characters/create/sheet?draft=<id>`).
- Telnet `petition` only points at the web page and shows the status of the player's own
  petition (`commands/account/staff_contact.py`).

# ADR-6192: A staff upload only adds rows

The admin's fixture upload page offered Merge and Replace. Merge could blank the columns that a file left out. Replace deleted every row of a type before it loaded the file. Production holds the only copy of our authored content (ADR-0237), so an upload now adds rows that do not exist and skips or refuses everything else, as the table pastes already did (ADR-0282). We rejected keeping Replace for recovery from an export file, because `infra/scripts/restore.sh` restores a backup and asks for an explicit overwrite flag. We rejected a repaired Merge (#6188), because a wrong file would still change rows with no way back. The cost is that staff edit existing rows by hand in the admin.

> Status: accepted · Source: #6192, ApostateCD's ruling 2027-01-01 after talking to TehomCD · Supersedes the Import Data trade-off in ADR-0201

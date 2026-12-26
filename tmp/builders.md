# Shared test builders: get four stacked pull requests ready for review

You work on Arx II, a multiplayer role-playing game with a Django/Evennia backend and a React frontend. The repository Arx-Game/arxii is cloned here. Read `CLAUDE.md` first and follow it.

Four draft pull requests move the frontend tests of issue #5682 to one shared builder for each server object. They are stacked, so work from the bottom up:

| Pull request | Branch | Base branch |
|---|---|---|
| #5945 | `claude/5682-accounts-and-checks` | `claude/5698-stories-and-maps` |
| #5946 | `claude/5682-scenes` | `claude/5682-accounts-and-checks` |
| #5947 | `claude/5682-game` | `claude/5682-scenes` |
| #5948 | `claude/5682-combat` | `claude/5682-game` |

The three pull requests below them (#5940, #5941, #5942) had a review of the same kind of change. Read its comments on those three first, with their answers: the same faults are in these four. Repair them here before a reviewer finds them.

## The rule

A test keeps every value that differs from the shared default, unless neither the component nor the test reads that value. The pull request lists each value it dropped for that reason. No test is removed or renamed, and no assertion changes.

## The tool

`git show origin/claude/audit-brief:tmp/objdiff.cjs > /tmp/objdiff.cjs`, then `node /tmp/objdiff.cjs <base ref> <head ref> [part of a file name]` after `pnpm install` in `frontend/`. It builds every object that comes from a shared builder, and the object the same place in the same test built before, and compares them. It prints:

- `makeX.field: old -> new`: a value that changed. `"ABSENT" -> value` means that the old object did not have the field.
- `repeats the default: ...`: an override that changes nothing, because the builder has the same value.
- `?`: an object it could not match. Read those in the diff.
- `<param x>` and `<name>` are arguments and mocks it does not know. Read those in the diff too.

It can be wrong: it calls a wrapper with no arguments. So a line is a reason to look, never a reason to edit unread.

## For each pull request, in order

1. `git fetch origin`, check out the branch, and merge its base branch in (`git merge`, never a rebase).
2. Run the tool against the base branch.
3. A value that changed: search the component and the test for the field. When something reads it, give the test its old value back. When nothing does, it belongs on the list in the body, by file.
4. An override that repeats the default: delete it, unless the test is about that very value. A test named "a round that is still being declared" keeps `status: 'declaring'`. When you keep one, the test must be about it.
5. Look for these by hand in the changed files:
   - a private builder or a whole object written by hand for something the shared file builds;
   - a cast (`as never`, `as unknown as`) that is only there because an object was partial and is complete now;
   - a wrapper that only sets values nothing reads;
   - the same block repeated in many tests, where one local helper says it once;
   - a value in a shared builder that is not in the server's type.
6. Run the changed test files with `pnpm vitest run <files>`, then `pnpm typecheck`, and `pnpm exec eslint <files>`. Never the whole suite: GitHub runs it.
7. Run the tool again. Its last line goes into the body.
8. For the fields that were absent before and are read by a component, run each such file once with the new default set to `undefined` in the builder, and undo that edit. The old value was `undefined`, so every test must still pass. When one fails, look at it: the default changes what the test shows. Write the result down for each file.

Then merge the repaired branch into the next one, and go on.

## Commit, push and the body

- Commit only the files you changed, with every path typed out: `git commit -m "..." -- <files>`. Commits end with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.
- Push each branch ONCE, when all four are done. Each push puts the tests at the end of a long queue.
- Correct the body of each pull request with `gh api -X PATCH repos/Arx-Game/arxii/pulls/<N> -F body=@file`. Keep its form, its `No issue:` or `Closes` line and its `No visual change:` line. `gh pr edit` and `gh issue` do not work here.
- The body carries the evidence, because a reviewer reads it first: the last line of the tool, the list of changed values by file with the search that shows nothing reads them, the runs of step 8 with their output, `pnpm typecheck` with its output, and one line that names the private builders that stay with the reason for each.
- Check each text with `python3 tools/hooks/prose_complexity.py <file>`. Plain short sentences, no question marks, no dash, no semicolon. Never write close, fix or resolve before a number like #5682 inside a sentence.
- Leave all four as drafts. Do not merge, approve, enqueue or subscribe to anything. Touch no other pull request and no production code.

## Report

Your last message is the report, under 900 characters: the four head commits, how many overrides you removed and how many values you gave back, what you kept on purpose, and what you could not check. You need not wait for GitHub's tests.

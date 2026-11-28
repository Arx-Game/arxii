"""Install the hooks in `tools/hooks/` into the user's Claude Code settings.

There are two: `deny_permission_prompts.py` (PermissionRequest) and
`prose_check.py` (PreToolUse, advisory, with its scorer `prose_complexity.py`
copied beside it). Each hook script is copied into `$CLAUDE_CONFIG_DIR/hooks/` (in the devcontainer,
`/home/vscode/.claude`, a named volume the host never reads), and the copy is
registered in `$CLAUDE_CONFIG_DIR/settings.json`. Registering the copy, not the
checkout's file, means the hook keeps working whatever branch the main checkout
or any worktree has checked out. The registered command also exits quietly if the
copy or python3 is ever missing.

This script is careful with `settings.json`:
  - if the file cannot be read or is not a settings object, it warns and changes
    nothing;
  - it adds or replaces only its own handler, and never removes anything else;
  - it writes a temporary file next to `settings.json` and renames it into place,
    so a crash mid-write cannot leave the file empty.
It always exits 0, so a failed install never fails container setup. Run by
`.devcontainer/post-create.sh`; safe to re-run.

Usage: python3 tools/hooks/install.py [--config-dir PATH]
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent / "deny_permission_prompts.py"
INSTALLED_NAME = "arxii_deny_permission_prompts.py"
EVENT = "PermissionRequest"
MATCHER = "Bash"

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Hook:
    source: Path
    installed_name: str
    event: str
    matcher: str
    # Files the hook imports, copied beside it as (source, installed name).
    support: tuple[tuple[Path, str], ...] = ()


HOOKS = (
    Hook(SOURCE, INSTALLED_NAME, EVENT, MATCHER),
    Hook(
        HERE / "prose_check.py",
        "arxii_prose_check.py",
        "PreToolUse",
        "Bash",
        ((HERE / "prose_complexity.py", "arxii_prose_complexity.py"),),
    ),
)

# Registrations written by the first version of this installer (PR #5132, before
# review). They pointed at the main checkout and must be cleaned up on upgrade.
LEGACY_COMMANDS = frozenset(
    {
        "python3 /workspaces/arxii/tools/hooks/deny_permission_prompts.py",
        "python3 /workspaces/arxii/tools/hooks/reject_computed_commit_paths.py",
    }
)


def default_config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def hook_command(script: Path) -> str:
    """A command that runs the hook, or exits 0 if the script or python3 is missing."""
    body = 'f="$1"; [ -f "$f" ] && command -v python3 >/dev/null 2>&1 || exit 0; exec python3 "$f"'
    return f"sh -c {shlex.quote(body)} arxii-hook {shlex.quote(str(script))}"


def is_ours(handler: object, command: str) -> bool:
    if not isinstance(handler, dict) or not isinstance(handler.get("command"), str):
        return False
    return handler["command"] in LEGACY_COMMANDS | {command}


def install(settings: dict, command: str, event: str = EVENT, matcher: str = MATCHER) -> dict:
    """Return settings with exactly one handler running `command`, under event/matcher."""
    hooks = settings.setdefault("hooks", {})
    for existing_event, groups in list(hooks.items()):
        if not isinstance(groups, list):
            continue
        kept_groups = []
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                kept_groups.append(group)
                continue
            handlers = [handler for handler in group["hooks"] if not is_ours(handler, command)]
            if handlers or len(handlers) == len(group["hooks"]):
                kept_groups.append({**group, "hooks": handlers})
        hooks[existing_event] = kept_groups
    hooks.setdefault(event, []).append(
        {"matcher": matcher, "hooks": [{"type": "command", "command": command}]}
    )
    return settings


def read_settings(path: Path) -> dict | None:
    if not path.exists():
        return {}
    try:
        settings = json.loads(path.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        print(f"[hooks] {path} could not be read ({error}); left unchanged.", file=sys.stderr)
        return None
    hooks = settings.get("hooks", {}) if isinstance(settings, dict) else None
    events = {hook.event for hook in HOOKS}
    if not isinstance(hooks, dict) or not all(
        isinstance(hooks.get(event, []), list) for event in events
    ):
        print(f"[hooks] {path} is not a settings object; left unchanged.", file=sys.stderr)
        return None
    return settings


def write_atomically(path: Path, text: str) -> None:
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".settings.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w") as temp_file:
            temp_file.write(text)
        if path.exists():
            shutil.copymode(path, temp_name)
        Path(temp_name).replace(path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def run(config_dir: Path) -> bool:
    # resolve() follows a symlinked settings.json, so the rename replaces its target
    # instead of swapping the link for a regular file.
    settings_path = (config_dir / "settings.json").resolve()
    settings = read_settings(settings_path)
    if settings is None:
        return False
    hooks_dir = config_dir / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    for hook in HOOKS:
        installed = hooks_dir / hook.installed_name
        for support_source, support_name in hook.support:
            shutil.copyfile(support_source, hooks_dir / support_name)
        shutil.copyfile(hook.source, installed)
        settings = install(settings, hook_command(installed), hook.event, hook.matcher)
        print(f"[hooks] Installed {installed} for {hook.event}/{hook.matcher}")
    write_atomically(settings_path, json.dumps(settings, indent=2) + "\n")
    print(f"[hooks] Registered them in {settings_path}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config-dir", type=Path, default=default_config_dir())
    args = parser.parse_args()
    try:
        run(args.config_dir)
    except Exception as error:  # noqa: BLE001 - an install failure must never fail setup
        print(f"[hooks] install failed ({error!r}); settings left as they were.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

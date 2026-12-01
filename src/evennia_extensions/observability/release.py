"""The commit a game process loaded its code from, for Sentry's ``release`` tag."""

from pathlib import Path
import subprocess

# src/evennia_extensions/observability/release.py -> the checkout's root.
CHECKOUT_ROOT = Path(__file__).resolve().parents[3]


def loaded_release(checkout_root: Path = CHECKOUT_ROOT) -> str | None:
    """Return the commit checked out at ``checkout_root``, or None outside a git checkout.

    Settings calls this once at startup, so each process reports the code it loaded.
    The deploy used to stamp the commit into the EnvironmentFile instead. systemd
    reads that file only when the unit starts, and a reloaded Server inherits the
    Portal's environment, so every reloaded Server reported the commit that was
    live when the Portal last started.
    """
    try:
        result = subprocess.run(
            ["git", "-C", str(checkout_root), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None

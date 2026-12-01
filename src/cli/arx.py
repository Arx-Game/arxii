# scripts/arx.py
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

import typer

app = typer.Typer()

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SRC_DIR = PROJECT_ROOT / "src"
ENV_FILE = SRC_DIR / ".env"

_WINDOWS = "Windows"
_DJANGO_SETTINGS_KEY = "DJANGO_SETTINGS_MODULE"
_ALLOW_INTEGRATION_KEY = "ALLOW_INTEGRATION_TESTS"

# Each parallel worker loads a full Django+Evennia stack (~350MB resident), so the
# ceiling that matters is memory, not cores. Django's bare ``--parallel`` resolves to
# cpu_count(), which exhausts a memory-capped devcontainer long before it saturates
# the CPU: two concurrent 8-worker runs from separate worktrees consumed ~6GB and all
# of swap, wedging the container until the runs were killed. Deriving the count from
# *available* memory also makes a second concurrent run self-limit, because the first
# run's resident set has already shrunk what the second one sees.
_MB_PER_TEST_WORKER = 500
_MAX_WORKERS_ENV_KEY = "ARX_TEST_MAX_WORKERS"


def _available_memory_mb() -> int | None:
    """Return MemAvailable in MB, or None when the platform does not expose it."""
    try:
        with Path("/proc/meminfo").open(encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def _parallel_worker_count() -> int:
    """Number of test workers to request, capped by available memory.

    ``ARX_TEST_MAX_WORKERS`` overrides the derived value; an unparseable override is
    ignored rather than fatal, so a bad env var degrades to the default instead of
    breaking every test invocation.
    """
    override = os.environ.get(_MAX_WORKERS_ENV_KEY)
    if override:
        try:
            return max(1, int(override))
        except ValueError:
            pass
    workers = os.cpu_count() or 1
    available_mb = _available_memory_mb()
    if available_mb is not None:
        workers = min(workers, max(1, available_mb // _MB_PER_TEST_WORKER))
    return workers


# Define typer options/arguments as module-level variables to avoid B008
TEST_ARGS_ARG = typer.Argument(None, help="Test apps/modules to run")
PARALLEL_OPTION = typer.Option(False, "--parallel", "-p", help="Run tests in parallel")
KEEPDB_OPTION = typer.Option(
    False,
    "--keepdb",
    "-k",
    help="Keep test database between runs",
)
FAILFAST_OPTION = typer.Option(False, "--failfast", "-f", help="Stop on first failure")
VERBOSITY_OPTION = typer.Option(1, "--verbosity", "-v", help="Verbosity level (0-3)")
TIMING_OPTION = typer.Option(
    False,
    "--timing",
    "-t",
    help="Show test timing with unittest -v flag",
)
COVERAGE_OPTION = typer.Option(
    False,
    "--coverage",
    "-c",
    help="Report test coverage after running",
)
PRODUCTION_SETTINGS_OPTION = typer.Option(
    False,
    "--production-settings",
    help="Use production settings instead of optimized test settings",
)
SQLITE_OPTION = typer.Option(
    False,
    "--sqlite",
    help=(
        "Use SQLite in-memory test DB (fast inner-loop tier). "
        "Tests with @tag('postgres') will be skipped."
    ),
)
EXCLUDE_TAG_OPTION = typer.Option(
    [],
    "--exclude-tag",
    help=(
        "Skip tests decorated with @tag(<name>). Repeatable. Passed through "
        "to Django's test runner. --sqlite already skips @tag('postgres')."
    ),
)
TAG_OPTION = typer.Option(
    [],
    "--tag",
    help=(
        "Run only tests decorated with @tag(<name>). Repeatable. Passed through "
        "to Django's test runner."
    ),
)
SHELL_COMMAND_OPTION = typer.Option(
    None,
    "-c",
    "--command",
    help="Execute code in the shell and exit",
)


def setup_env():
    os.chdir(SRC_DIR)
    # Load .env first to allow DJANGO_SETTINGS_MODULE override
    if ENV_FILE.exists():
        from dotenv import load_dotenv

        load_dotenv(ENV_FILE, override=True)

    # Set default settings module if not specified in .env
    if _DJANGO_SETTINGS_KEY not in os.environ:
        os.environ[_DJANGO_SETTINGS_KEY] = "server.conf.settings"


def ensure_frontend_deps():
    """Check if frontend dependencies need to be installed."""
    import platform

    frontend_dir = PROJECT_ROOT / "frontend"
    node_modules = frontend_dir / "node_modules"
    package_json = frontend_dir / "package.json"

    # On Windows, we need shell=True for pnpm to be found via PATH
    use_shell = platform.system() == _WINDOWS

    # If node_modules doesn't exist, definitely need to install
    if not node_modules.exists():
        typer.echo("Frontend dependencies not found, installing...")
        subprocess.run(["pnpm", "install"], cwd=frontend_dir, check=True, shell=use_shell)
        return

    # Quick check: if package.json is newer than node_modules, reinstall
    if package_json.exists() and package_json.stat().st_mtime > node_modules.stat().st_mtime:
        typer.echo("Package.json updated, reinstalling frontend dependencies...")
        subprocess.run(["pnpm", "install"], cwd=frontend_dir, check=True, shell=use_shell)


@app.command()
def shell(command: str | None = SHELL_COMMAND_OPTION) -> None:
    """Start Evennia shell with correct settings."""
    setup_env()
    cmd = ["evennia", "shell"]
    if command:
        cmd += ["-c", command]
    subprocess.run(cmd, check=False)


@app.command(name="test")
def run_tests(  # noqa: C901
    args: list[str] = TEST_ARGS_ARG,
    parallel: bool = PARALLEL_OPTION,
    keepdb: bool = KEEPDB_OPTION,
    failfast: bool = FAILFAST_OPTION,
    verbosity: int = VERBOSITY_OPTION,
    timing: bool = TIMING_OPTION,
    coverage: bool = COVERAGE_OPTION,
    production_settings: bool = PRODUCTION_SETTINGS_OPTION,
    sqlite: bool = SQLITE_OPTION,
    exclude_tag: list[str] = EXCLUDE_TAG_OPTION,
    tag: list[str] = TAG_OPTION,
) -> None:
    """Run Evennia tests with optimized test settings for performance.

    The function name differs from the CLI command to keep ``arx test`` stable
    without relying on test discovery conventions.

    By default, uses server.conf.test_settings which provides:
    - Postgres test DB (test_<DATABASE_NAME>) auto-created from migrations
    - Fast password hashing (MD5)
    - Reduced logging
    - Locmem email backend (no real emails sent)

    If this is a fresh environment, run ``arx manage migrate`` first so the
    database exists or the tests will fail.

    Examples:
        arx test                           # Run all tests (optimized)
        arx test world.roster              # Run specific app tests
        arx test --parallel --keepdb       # Fast test run
        arx test --failfast -v2            # Stop on first failure, verbose
        arx test --timing                  # Show individual test timings
        arx test --coverage                # Display coverage report
        arx test --production-settings     # Use production settings instead
    """
    setup_env()
    # Use optimized test settings by default, production settings if requested.
    # Pass the bare filename to Evennia's --settings flag: Evennia prepends "server.conf."
    # internally to build the fully-qualified dotted path. Django's management layer
    # then sets DJANGO_SETTINGS_MODULE to the bare name (e.g. "test_settings"). On
    # Windows, spawn-mode parallel workers inherit that env var and resolve it via the
    # src/test_settings.py / src/sqlite_test_settings.py shims (src/ is on sys.path via
    # the editable install .pth).
    if production_settings:
        settings_module = "settings"
    elif sqlite:
        settings_module = "sqlite_test_settings"
    else:
        settings_module = "test_settings"
    command = ["evennia", "test", f"--settings={settings_module}"]

    # Add performance options
    if parallel:
        command.append(f"--parallel={_parallel_worker_count()}")
    if keepdb:
        command.append("--keepdb")
    if failfast:
        command.append("--failfast")
    # The SQLite tier cannot run PostgreSQL-only tests (materialized views, DISTINCT ON).
    excluded = list(dict.fromkeys([*exclude_tag, *(["postgres"] if sqlite else [])]))
    for name in excluded:
        command += ["--exclude-tag", name]
    for name in tag:
        command += ["--tag", name]

    # Add verbosity
    MIN_VERBOSITY_FOR_TIMING = 2
    if timing and verbosity < MIN_VERBOSITY_FOR_TIMING:
        verbosity = MIN_VERBOSITY_FOR_TIMING  # Need verbosity 2 for our timing wrapper
    command.append(f"--verbosity={verbosity}")

    # Add timing wrapper if requested
    if timing:
        # Set environment variable to enable our timing wrapper
        os.environ["ARX_TEST_TIMING"] = "1"

    # Add test arguments
    if args:
        command += args

    if coverage:
        result = subprocess.run(
            [
                "coverage",
                "run",
                "--source=.",
                "--omit=*/tests/*",
                "-m",
                *command,
            ],
            check=False,
        )
        subprocess.run(["coverage", "report"], check=False)
        raise typer.Exit(result.returncode)
    result = subprocess.run(command, check=False)
    raise typer.Exit(result.returncode)


@app.command(name="testfast")
def run_tests_fast(
    args: list[str] = TEST_ARGS_ARG,
    production_settings: bool = PRODUCTION_SETTINGS_OPTION,
) -> None:
    """Run tests with performance optimizations.

    Uses optimized test settings by default.
    Equivalent to: arx test --keepdb --failfast -v1
    """
    setup_env()
    settings_module = "settings" if production_settings else "test_settings"
    command = [
        "evennia",
        "test",
        f"--settings={settings_module}",
        "--keepdb",
        "--failfast",
        "--verbosity=1",
    ]

    if args:
        command += args

    result = subprocess.run(command, check=False)
    raise typer.Exit(result.returncode)


@app.command()
def seed(target: str = typer.Argument("dev", help="What to seed (default: dev)")) -> None:
    """Seed sane defaults into the database (e.g. `arx seed dev`)."""
    setup_env()
    subprocess.run(["evennia", "seed", target], check=True)


@app.command(
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
)
def manage(ctx: typer.Context, command: str) -> None:
    """Run arbitrary Django management commands."""
    setup_env()
    cmd_list = ["evennia", command]
    if ctx.args:
        cmd_list += list(ctx.args)
    subprocess.run(cmd_list, check=True)


@app.command()
def build():
    """Build the frontend assets."""
    import platform

    ensure_frontend_deps()
    use_shell = platform.system() == _WINDOWS
    subprocess.run(["pnpm", "build"], cwd=PROJECT_ROOT / "frontend", check=True, shell=use_shell)


@app.command()
def serve():
    """Build frontend, gather static files, and start Evennia.

    This runs the React production build, collects static assets, and then
    launches the Evennia server. Automatically installs frontend dependencies
    if needed.
    """
    build()
    setup_env()
    subprocess.run(["evennia", "collectstatic", "--noinput"], check=False)
    subprocess.run(["evennia", "start"], check=False)


EVENNIA_KEYWORDS = ["evennia", "twistd", "server.py", "portal.py"]


def _is_evennia_process(cmdline: str) -> bool:
    """Check if a command line belongs to an Evennia process."""
    cmdline_lower = cmdline.lower()
    return any(keyword in cmdline_lower for keyword in EVENNIA_KEYWORDS)


def _find_evennia_processes_windows() -> list[dict]:
    """Find Evennia processes on Windows using WMIC."""
    processes = []
    result = subprocess.run(
        ["wmic", "process", "where", "name='python.exe'", "get", "processid,commandline"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return processes

    lines = result.stdout.strip().split("\n")
    for raw_line in lines[1:]:  # Skip header
        line = raw_line.strip()
        if not line or not _is_evennia_process(line):
            continue
        # WMIC output is "CommandLine  ProcessId"
        parts = line.rsplit(maxsplit=1)
        if len(parts) == 2 and parts[1].isdigit():  # noqa: PLR2004
            processes.append({"pid": int(parts[1]), "cmdline": parts[0].strip()})

    return processes


def _find_evennia_processes_unix() -> list[dict]:
    """Find Evennia processes on Unix using ps."""
    processes = []
    result = subprocess.run(
        ["ps", "aux"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return processes

    _python_marker = "python"
    for line in result.stdout.strip().split("\n")[1:]:  # Skip header
        if _python_marker not in line.lower() or not _is_evennia_process(line):
            continue
        parts = line.split()
        if len(parts) > 1 and parts[1].isdigit():
            cmdline = " ".join(parts[10:])
            processes.append({"pid": int(parts[1]), "cmdline": cmdline})

    return processes


def _find_evennia_processes() -> list[dict]:
    """Find all Python processes that might be Evennia-related.

    Returns list of dicts with 'pid' and 'cmdline' keys.
    """
    import platform

    try:
        if platform.system() == _WINDOWS:
            return _find_evennia_processes_windows()
        return _find_evennia_processes_unix()
    except Exception as exc:  # noqa: BLE001 — CLI discovery boundary
        typer.echo(f"WARNING: process discovery failed: {exc!r}", err=True)
        return []


def _kill_process(pid: int) -> bool:
    """Kill a process by PID. Returns True if successful."""
    import platform

    try:
        if platform.system() == _WINDOWS:
            result = subprocess.run(
                ["taskkill", "/F", "/PID", str(pid)],
                capture_output=True,
                check=False,
            )
            return result.returncode == 0

        import signal

        os.kill(pid, signal.SIGKILL)
        return True
    except Exception as exc:  # noqa: BLE001 — per-process kill isolation
        typer.echo(f"WARNING: could not kill pid {pid}: {exc!r}", err=True)
        return False


_MAX_ANCESTOR_DEPTH = 8
_ZOMBIE_STATE = "Z"  # /proc/<pid>/stat state letter of a process that exited but is not reaped
_DEFUNCT_MARKER = "<defunct>"  # what ps prints as the command of the same
# A checkout nests its worktrees here; a path under this prefix is the worktree's, not ours.
_NESTED_WORKTREES = (".claude", "worktrees")
# `evennia test ...`, `arx test ...`, `manage.py test ...`, with optional flags before `test`.
_TEST_RUN_PATTERN = re.compile(
    r"(?:evennia|arx|manage\.py)(?:\.exe)?[\"']?(?:\s+-\S+)*\s+test(?:\s|$)"
)


@dataclass(frozen=True)
class _ProcessInfo:
    """What the cleanup knows about one candidate process.

    ``cwd`` and ``interpreter`` are None where the platform does not let us read them
    (Windows, macOS, or a process that exited or belongs to another user).
    """

    pid: int
    cmdline: str
    state: str = ""
    cwd: Path | None = None
    interpreter: Path | None = None
    ancestor_cmdlines: tuple[str, ...] = ()
    is_this_start: bool = False


@dataclass(frozen=True)
class _CleanupVerdict:
    """Whether the cleanup kills a process, and the reason printed beside it."""

    kill: bool
    reason: str


def _is_test_run(cmdline: str) -> bool:
    """Check if a command line is a test run (`evennia test`, `arx test`)."""
    return _TEST_RUN_PATTERN.search(cmdline) is not None


def _inside_checkout(path: Path | None, root: Path) -> bool:
    """Check if a path lies in this checkout and not in a worktree nested under it."""
    if path is None:
        return False
    try:
        relative = path.relative_to(root)
    except ValueError:
        return False
    return relative.parts[: len(_NESTED_WORKTREES)] != _NESTED_WORKTREES


def _cleanup_verdict(proc: _ProcessInfo, checkout_root: Path) -> _CleanupVerdict:
    """Decide whether the start-up cleanup kills a process of this checkout.

    The cleanup exists to remove this checkout's own stale server and portal after a
    crash. It leaves test runs, dead processes and anything from another checkout alone.
    The working directory names the checkout when it can be read, because a server's
    working directory is its checkout's ``src``; the launched interpreter path
    (``<checkout>/.venv/bin/python``) names it only when the working directory cannot be
    read, so a process whose two paths disagree is never taken for this checkout's.
    Where neither can be read, the checkout cannot be told and the process is treated
    as stale, as it was before.
    """
    if proc.is_this_start:
        return _CleanupVerdict(False, "this start command or what launched it")
    if proc.state == _ZOMBIE_STATE or _DEFUNCT_MARKER in proc.cmdline:
        return _CleanupVerdict(False, "already dead (defunct)")
    if _is_test_run(proc.cmdline):
        return _CleanupVerdict(False, "a test run")
    if any(_is_test_run(parent) for parent in proc.ancestor_cmdlines):
        return _CleanupVerdict(False, "started by a test run")
    where = proc.cwd if proc.cwd is not None else proc.interpreter
    if where is None:
        return _CleanupVerdict(True, "checkout unknown, treated as stale")
    if _inside_checkout(where, checkout_root):
        return _CleanupVerdict(True, "belongs to this checkout")
    return _CleanupVerdict(False, f"belongs to another checkout ({where})")


def _read_proc_stat(pid: int) -> tuple[str, int] | None:
    """Return (state letter, parent pid) from /proc/<pid>/stat, or None if unreadable."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        # The fields after the ")" that closes the command name are: state, parent pid, ...
        state, parent_pid, *_rest = raw.rpartition(")")[2].split()
        return state, int(parent_pid)
    except (OSError, ValueError):
        return None


def _read_proc_argv(pid: int) -> list[str]:
    """Return the argument vector from /proc/<pid>/cmdline, or [] if unreadable."""
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return []
    return [part.decode("utf-8", errors="replace") for part in raw.split(b"\0") if part]


def _read_proc_cwd(pid: int) -> Path | None:
    """Return the resolved working directory of a process, or None if unreadable."""
    try:
        return Path(f"/proc/{pid}/cwd").readlink().resolve()
    except OSError:
        return None


def _interpreter_path(argv: list[str], cwd: Path | None) -> Path | None:
    """Return the interpreter path as launched, with its directory resolved.

    /proc/<pid>/exe is no use here: every venv's python resolves to the same shared
    interpreter outside any checkout. The launched path (``<checkout>/.venv/bin/python``)
    is what names the checkout, so only its directory is resolved and the final
    symlink is kept.
    """
    if not argv:
        return None
    launched = Path(argv[0])
    if not launched.is_absolute():
        if cwd is None:
            return None
        launched = cwd / launched
    return launched.parent.resolve() / launched.name


def _ancestor_pids(pid: int) -> tuple[int, ...]:
    """Return the pids of a process's parents, nearest first, stopping at init."""
    found: list[int] = []
    stat = _read_proc_stat(pid)
    for _ in range(_MAX_ANCESTOR_DEPTH):
        if stat is None or stat[1] <= 1:
            break
        found.append(stat[1])
        stat = _read_proc_stat(stat[1])
    return tuple(found)


def _ancestor_cmdlines(pid: int) -> tuple[str, ...]:
    """Return the command lines of a process's parents, nearest first.

    A daemonized server is reparented to init, so this only protects processes that
    still have a living parent, such as the workers a test run forks.
    """
    return tuple(" ".join(_read_proc_argv(parent)) for parent in _ancestor_pids(pid))


def _this_start_lineage() -> frozenset[int]:
    """Return the pids of this ``arx start`` and the shells and tools that launched it."""
    return frozenset({os.getpid(), *_ancestor_pids(os.getpid())})


def _describe_process(proc: dict, this_start: frozenset[int] = frozenset()) -> _ProcessInfo:
    """Build a _ProcessInfo for a discovered process, reading /proc where it exists."""
    pid = proc["pid"]
    stat = _read_proc_stat(pid)
    cwd = _read_proc_cwd(pid)
    argv = _read_proc_argv(pid)
    return _ProcessInfo(
        pid=pid,
        # /proc holds the whole argument vector; ps and wmic text may be cut short.
        cmdline=" ".join(argv) or proc["cmdline"],
        state=stat[0] if stat else "",
        cwd=cwd,
        interpreter=_interpreter_path(argv, cwd),
        ancestor_cmdlines=_ancestor_cmdlines(pid),
        is_this_start=pid in this_start,
    )


def _process_role(cmdline: str) -> str:
    """Name what a process is for the cleanup report: server, portal, test run or other."""
    if _is_test_run(cmdline):
        return "test run"
    for role in ("portal", "server"):
        if f"{role}.py" in cmdline:
            return role
    return "evennia process"


def _cleanup_stale_processes() -> int:
    """Kill this checkout's stale Evennia processes. Returns count of killed processes.

    Prints one line per candidate: what was killed and what was left alone and why, so a
    developer can see that another checkout's server or test run was not touched.
    """
    this_start = _this_start_lineage()
    processes = [_describe_process(proc, this_start) for proc in _find_evennia_processes()]
    if not processes:
        return 0

    killed = 0
    for proc in processes:
        verdict = _cleanup_verdict(proc, PROJECT_ROOT)
        role = _process_role(proc.cmdline)
        if not verdict.kill:
            typer.echo(f"  left alone: pid {proc.pid} ({role}): {verdict.reason}")
        elif _kill_process(proc.pid):
            killed += 1
            typer.echo(f"  killed: pid {proc.pid} ({role}): {verdict.reason}")
        else:
            typer.echo(f"  could not kill: pid {proc.pid} ({role}): {verdict.reason}")

    if killed:
        typer.echo(f"Killed {killed} stale process(es).")
        # Give processes a moment to fully terminate
        import time

        time.sleep(0.5)

    return killed


def _cleanup_pid_files() -> list[str]:
    """Remove stale Evennia PID files. Returns list of removed files."""
    removed = []
    pid_dir = SRC_DIR / "server"

    for pattern in ["*.pid", "*.pid2"]:
        for pid_file in pid_dir.glob(pattern):
            try:
                pid_file.unlink()
                removed.append(str(pid_file))
            except OSError:
                pass

    return removed


@app.command()
def start():
    """Start the Evennia server.

    Automatically cleans up this checkout's stale Evennia server and portal
    processes before starting to prevent duplicate instances. Test runs and
    processes of other checkouts or worktrees are left alone.
    """
    setup_env()

    # Auto-cleanup: kill this checkout's stale Evennia processes before starting
    _cleanup_stale_processes()

    cmd = ["evennia", "start"]
    # If using custom settings (not default), pass --settings flag
    settings_module = os.environ.get("DJANGO_SETTINGS_MODULE", "server.conf.settings")
    if settings_module != "server.conf.settings":
        # Extract module name (e.g., "dev_settings" from "server.conf.dev_settings")
        settings_file = settings_module.split(".")[-1]
        cmd.extend(["--settings", settings_file])
    subprocess.run(cmd, check=False)


HARD_STOP_OPTION = typer.Option(
    False,
    "--hard",
    "-H",
    help="Force-kill all Evennia processes (use when normal stop hangs)",
)


@app.command()
def stop(hard: bool = HARD_STOP_OPTION):
    """Stop the Evennia server.

    Use --hard when the server is hung and normal stop doesn't work.
    This will force-kill all Evennia-related Python processes and clean up PID files.
    """
    setup_env()

    if not hard:
        subprocess.run(["evennia", "stop"], check=False)
        return

    # Hard stop: find and kill all Evennia processes
    typer.echo("Hard stop: finding Evennia processes...")

    processes = _find_evennia_processes()

    if not processes:
        typer.echo("No Evennia processes found.")
    else:
        typer.echo(f"Found {len(processes)} Evennia process(es):")
        for proc in processes:
            typer.echo(f"  PID {proc['pid']}: {proc['cmdline'][:60]}...")

        typer.echo("\nKilling processes...")
        for proc in processes:
            pid = proc["pid"]
            if _kill_process(pid):
                typer.echo(f"  Killed PID {pid}")
            else:
                typer.echo(f"  Failed to kill PID {pid}")

    # Clean up PID files
    removed_files = _cleanup_pid_files()
    if removed_files:
        typer.echo(f"\nRemoved {len(removed_files)} PID file(s):")
        for f in removed_files:
            typer.echo(f"  {f}")

    typer.echo("\nHard stop complete. You can now run 'arx start' to restart.")


@app.command()
def reload():
    """Reload the Evennia server."""
    setup_env()
    cmd = ["evennia", "reload"]
    # If using custom settings (not default), pass --settings flag
    settings_module = os.environ.get("DJANGO_SETTINGS_MODULE", "server.conf.settings")
    if settings_module != "server.conf.settings":
        # Extract module name (e.g., "dev_settings" from "server.conf.dev_settings")
        settings_file = settings_module.split(".")[-1]
        cmd.extend(["--settings", settings_file])
    subprocess.run(cmd, check=False)


def _backup_env_file(env_file: Path, env_backup: Path) -> None:
    """Backup .env file."""
    typer.echo(f"Backing up .env to {env_backup}...")
    if not env_file.exists():
        typer.echo(f"ERROR: .env file not found at {env_file}")
        typer.echo("Please copy .env.example to .env first.")
        raise typer.Exit(1) from None

    # copyfile, not read_text/write_text: a backup should be byte-identical, and a
    # text round-trip would normalise CRLF so the "restore" could not restore it.
    shutil.copyfile(env_file, env_backup)
    typer.echo("SUCCESS: Backed up .env")


def _restore_env_file(env_file: Path, env_backup: Path) -> None:
    """Restore .env file from backup."""
    if not env_backup.exists():
        typer.echo("WARNING: No .env backup found to restore")
        return

    typer.echo("\nRestoring original .env...")
    shutil.copyfile(env_backup, env_file)
    env_backup.unlink()
    typer.echo("SUCCESS: Restored original .env")


def _get_ngrok_status() -> dict | None:
    """Get current ngrok tunnel status from local API.

    Returns dict with tunnel info if ngrok is running, None otherwise.
    """
    try:
        import requests

        response = requests.get("http://localhost:4040/api/tunnels", timeout=2)
        if response.status_code == 200:  # noqa: PLR2004
            data = response.json()
            tunnels = data.get("tunnels", [])
            if tunnels:
                # Return the first HTTPS tunnel
                for tunnel in tunnels:
                    _https_proto = "https"
                    if tunnel.get("proto") == _https_proto:
                        config_addr = tunnel.get("config", {}).get("addr", "")
                        port = config_addr.split(":")[-1]
                        return {
                            "url": tunnel.get("public_url"),
                            "port": port,
                        }
    except requests.RequestException:
        pass
    return None


def _kill_ngrok() -> None:
    """Kill any running ngrok processes."""
    import platform

    system = platform.system()
    try:
        if system == _WINDOWS:
            subprocess.run(
                ["taskkill", "/F", "/IM", "ngrok.exe"],
                capture_output=True,
                check=False,
            )
        else:
            subprocess.run(["pkill", "-9", "ngrok"], capture_output=True, check=False)
    except OSError:
        pass


def _rewrite_env_keys(env_file: Path, values: dict[str, str]) -> None:
    """Set each ``KEY=value`` in ``env_file``, appending any key that is not already there.

    One pass over the file: a line whose key we are setting is replaced, anything
    else is copied through, and whatever was never seen is appended at the end.

    Raises ``ValueError`` if a value spans lines - see the guard below.
    """
    for key, value in values.items():
        # Values reach here from the ngrok API's tunnel URL, not from us. A newline
        # in one would end the KEY=value line and let whatever followed it land in
        # .env as its own setting, so refuse rather than write it.
        if "\n" in value or "\r" in value:
            msg = f"Refusing to write a multi-line value for {key} into {env_file.name}."
            raise ValueError(msg)

    remaining = dict(values)
    updated: list[str] = []
    for line in env_file.read_text(encoding="utf-8").splitlines(keepends=True):
        key = next((k for k in remaining if line.startswith(f"{k}=")), None)
        updated.append(line if key is None else f"{key}={remaining.pop(key)}\n")
    if remaining:
        updated.append("\n# Added by arx ngrok\n")
        updated.extend(f"{k}={v}\n" for k, v in remaining.items())
    # Written through a handle rather than Path.write_text: the content is the file's
    # own prior contents plus our values, and handing that to write_text trips
    # SonarCloud's pythonsecurity:S2083, which models write_text's positional argument
    # as a path (it is the data; the path is the receiver). writelines is not a path
    # API, so there is nothing to mis-model. Do not "simplify" this back.
    with env_file.open("w", encoding="utf-8") as handle:
        handle.writelines(updated)


def _update_env_with_ngrok_url(env_file: Path, ngrok_url: str) -> None:
    """Point .env (and frontend/.env) at the tunnel."""
    typer.echo("\nUpdating .env with ngrok URL...")
    csrf_origins = f"{ngrok_url},http://localhost:4001,http://localhost:3000"
    _rewrite_env_keys(env_file, {"FRONTEND_URL": ngrok_url, "CSRF_TRUSTED_ORIGINS": csrf_origins})
    typer.echo(f"SUCCESS: Updated FRONTEND_URL={ngrok_url}")
    typer.echo(f"SUCCESS: Updated CSRF_TRUSTED_ORIGINS={csrf_origins}")

    frontend_env = env_file.parent.parent / "frontend" / ".env"
    ngrok_hostname = ngrok_url.replace("https://", "").replace("http://", "")
    if frontend_env.exists():
        _rewrite_env_keys(frontend_env, {"VITE_ALLOWED_HOSTS": ngrok_hostname})
        typer.echo(f"SUCCESS: Updated frontend/.env VITE_ALLOWED_HOSTS={ngrok_hostname}")
    else:
        with frontend_env.open("w", encoding="utf-8") as handle:
            handle.write(f"# Added by arx ngrok\nVITE_ALLOWED_HOSTS={ngrok_hostname}\n")
        typer.echo(f"SUCCESS: Created frontend/.env with VITE_ALLOWED_HOSTS={ngrok_hostname}")


def _stop_tunnel(tunnel: Any) -> None:
    """Disconnect the tunnel, reporting rather than raising: this runs from atexit."""
    from pyngrok import ngrok as pyngrok

    try:
        typer.echo("\nStopping ngrok tunnel...")
        pyngrok.disconnect(tunnel.public_url)
        typer.echo("SUCCESS: Stopped ngrok tunnel")
    except Exception as exc:  # noqa: BLE001 — atexit cleanup boundary
        typer.echo(f"WARNING: Error stopping ngrok: {exc!r}", err=True)


def _print_tunnel_failure(exc: object) -> None:
    """Explain a failed tunnel start."""
    typer.echo(f"ERROR: Failed to start ngrok: {exc}")
    typer.echo("\nTroubleshooting:")
    typer.echo("1. Make sure ngrok is installed: https://ngrok.com/download")
    typer.echo("2. Sign up for a free ngrok account")
    typer.echo("3. Run: ngrok config add-authtoken <your-token>")


def _print_tunnel_ready(public_url: str) -> None:
    """Print the checklist for using the live tunnel."""
    typer.echo("\n" + "=" * 70)
    typer.echo("NGROK TUNNEL ACTIVE")
    typer.echo("=" * 70)
    typer.echo(f"\nPublic URL: {public_url}")
    typer.echo("\nNext steps:")
    typer.echo("1. Start Evennia server: cd src && uv run arx start")
    typer.echo("2. Start frontend: cd frontend && pnpm dev")
    typer.echo(f"3. Access your app at: {public_url}")
    typer.echo("\nPress Ctrl+C to stop ngrok and restore .env")
    typer.echo("=" * 70)


def _block_until_interrupt() -> None:
    """Hold the tunnel open until Ctrl+C; the registered cleanup restores .env."""
    import time

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass


def _exit_if_nothing_to_start(*, status_only: bool, force: bool) -> None:
    """Handle --status and the already-running tunnel, exiting when there is nothing to start."""
    import time

    if status_only:
        status = _get_ngrok_status()
        if status:
            typer.echo(f"Ngrok is running: {status['url']} (port {status['port']})")
        else:
            typer.echo("Ngrok is not running")
        raise typer.Exit(0)

    existing = _get_ngrok_status()
    if existing and not force:
        typer.echo(f"Ngrok is already running: {existing['url']} (port {existing['port']})")
        typer.echo("\nOptions:")
        typer.echo("1. Use the existing URL (shown above)")
        typer.echo("2. Run with --force to kill and restart: arx ngrok --force")
        raise typer.Exit(0)
    if existing:  # reached only with --force
        typer.echo("Killing existing ngrok process...")
        _kill_ngrok()
        time.sleep(1)  # Give it a moment to clean up


def _confirm_not_production() -> None:
    """Refuse to tunnel a production-looking .env without an explicit go-ahead."""
    setup_env()
    if not os.environ.get("RESEND_API_KEY"):
        return
    typer.echo("WARNING: RESEND_API_KEY is set in .env")
    typer.echo("This suggests you're NOT using dev_settings.py (console email backend).")
    typer.echo("Are you sure you want to run ngrok in a production-like setup?")
    if not typer.confirm("Continue anyway?"):
        raise typer.Exit(0)


@app.command()
def ngrok(
    port: int = typer.Option(3000, help="Port to expose (default: 3000)"),
    force: bool = typer.Option(False, "--force", "-f", help="Kill existing ngrok and restart"),
    status_only: bool = typer.Option(False, "--status", "-s", help="Show ngrok status and exit"),
):
    """Start ngrok tunnel and update .env with public URL.

    This automates ngrok setup for manual testing:
    - Starts ngrok tunnel on specified port (default: 3000 for frontend)
    - Backs up and updates .env with ngrok URL
    - Updates FRONTEND_URL and CSRF_TRUSTED_ORIGINS
    - Keeps running until Ctrl+C
    - Restores .env on exit

    IMPORTANT: Only use in development/local environments.
    Do not run this in production!

    Before running:
    1. Make sure ngrok is installed: https://ngrok.com/download
    2. Configure ngrok auth token: ngrok config add-authtoken <token>

    After running:
    1. Start Evennia server: cd src && uv run arx start
    2. Start frontend: cd frontend && pnpm dev
    3. Access your app via the ngrok URL
    4. Press Ctrl+C when done to restore .env

    Examples:
        arx ngrok                 # Expose port 3000 (frontend)
        arx ngrok --port 4001     # Expose port 4001 (Django)
        arx ngrok --status        # Check if ngrok is running
        arx ngrok --force         # Kill existing and restart
    """
    import atexit
    import signal

    _exit_if_nothing_to_start(status_only=status_only, force=force)

    try:
        from pyngrok import ngrok as pyngrok
        from pyngrok.conf import PyngrokConfig
    except ImportError:
        typer.echo("ERROR: pyngrok not installed.")
        typer.echo("Install with: uv sync")
        raise typer.Exit(1) from None

    _confirm_not_production()

    env_file = SRC_DIR / ".env"
    env_backup = SRC_DIR / ".env.ngrok_backup"
    tunnel = None

    def cleanup():
        """Restore .env and stop ngrok."""
        nonlocal tunnel
        typer.echo("\n" + "=" * 70)
        typer.echo("CLEANUP - Stopping ngrok and restoring .env")
        typer.echo("=" * 70)

        if tunnel:
            _stop_tunnel(tunnel)
        _restore_env_file(env_file, env_backup)

    def signal_handler(sig, frame):
        """Handle Ctrl+C gracefully."""
        typer.echo("\n\nReceived interrupt signal...")
        cleanup()
        sys.exit(0)

    # Register cleanup handlers
    atexit.register(cleanup)
    signal.signal(signal.SIGINT, signal_handler)

    # Backup .env
    _backup_env_file(env_file, env_backup)

    # Start ngrok
    typer.echo(f"\nStarting ngrok tunnel on port {port}...")
    try:
        conf = PyngrokConfig(region="us")
        tunnel = pyngrok.connect(port, bind_tls=True, pyngrok_config=conf)
        public_url = tunnel.public_url
        typer.echo(f"SUCCESS: ngrok tunnel started: {public_url}")
    except Exception as exc:  # noqa: BLE001
        _print_tunnel_failure(exc)
        cleanup()
        raise typer.Exit(1) from None

    # Update .env
    _update_env_with_ngrok_url(env_file, public_url)

    _print_tunnel_ready(public_url)
    _block_until_interrupt()


@app.command(name="integration-test")
def integration_test():
    """Set up integration test environment with automated ngrok configuration.

    SAFETY CHECK: Requires ALLOW_INTEGRATION_TESTS=true in .env
    This prevents accidentally running integration tests in production.

    This command wraps `arx ngrok` with an integration-testing checklist.
    It starts an ngrok tunnel on port 3000, updates .env, and prints
    next steps for manual testing of social auth and other external
    integrations.

    After running this command, you'll need to:
    1. Start Evennia backend (new terminal): arx start
    2. Start frontend (new terminal): cd frontend && pnpm dev
    3. Update provider redirect URIs (see docs/integrations/social-auth.md)
    4. Follow the testing checklist printed below

    Examples:
        arx integration-test    # Start integration test environment
    """
    setup_env()

    # Safety check: require explicit opt-in
    _true_val = "true"
    if os.environ.get(_ALLOW_INTEGRATION_KEY, "").lower() != _true_val:
        typer.echo("ERROR: Integration tests are not enabled.")
        typer.echo("")
        typer.echo("To enable integration testing, add this to src/.env:")
        typer.echo("  ALLOW_INTEGRATION_TESTS=true")
        typer.echo("")
        typer.echo("This safety check prevents accidentally running integration tests")
        typer.echo("in production environments.")
        raise typer.Exit(1)

    # Start ngrok via the existing ngrok command, then print the checklist.
    typer.echo("=" * 70)
    typer.echo("INTEGRATION TEST MODE")
    typer.echo("=" * 70)
    typer.echo("")
    typer.echo("Starting ngrok tunnel (port 3000)...")
    typer.echo("")
    ngrok()

    # ngrok() blocks until Ctrl+C; if we reach here, the user stopped it.
    typer.echo("")
    typer.echo("=" * 70)
    typer.echo("INTEGRATION TEST CHECKLIST")
    typer.echo("=" * 70)
    typer.echo("")
    typer.echo("While ngrok was running, did you complete these?")
    typer.echo("")
    typer.echo("  [ ] Updated redirect URIs in each provider console:")
    typer.echo("      Google:  https://console.cloud.google.com/apis/credentials")
    typer.echo("      Discord: https://discord.com/developers/applications")
    typer.echo("      Facebook: https://developers.facebook.com/apps/")
    typer.echo("")
    typer.echo("  [ ] Tested username/password registration")
    typer.echo("  [ ] Tested email verification flow")
    typer.echo("  [ ] Tested login → authenticated home page")
    typer.echo("  [ ] Tested social login (at least one provider)")
    typer.echo("  [ ] Tested protected route redirect (e.g. /journals while logged out)")
    typer.echo("")
    typer.echo("See docs/integrations/social-auth.md for provider setup details.")
    typer.echo("See frontend/e2e/user-journey.spec.ts for automated e2e tests.")
    typer.echo("=" * 70)


# Backup command options
BACKUP_DRY_RUN_OPTION = typer.Option(
    False,
    "--dry-run",
    help="Show what would be uploaded without making changes",
)
BACKUP_KEEP_LOCAL_OPTION = typer.Option(
    True,
    "--keep-local/--remove-local",
    help="Keep local backup file after upload (default: keep)",
)
BACKUP_LOCAL_ONLY_OPTION = typer.Option(
    False,
    "--local-only",
    help="Only create local backup, don't upload to Google Drive",
)
BACKUP_FULL_OPTION = typer.Option(
    False,
    "--full",
    help="Full database backup using pg_dump (instead of config-only)",
)
BACKUP_CLEANUP_OPTION = typer.Option(
    False,
    "--cleanup",
    help="Remove old backups beyond retention limit (30 config, 10 full)",
)


@app.command()
def backup(
    dry_run: bool = BACKUP_DRY_RUN_OPTION,
    keep_local: bool = BACKUP_KEEP_LOCAL_OPTION,
    local_only: bool = BACKUP_LOCAL_ONLY_OPTION,
    full: bool = BACKUP_FULL_OPTION,
    cleanup: bool = BACKUP_CLEANUP_OPTION,
) -> None:
    """Backup data to Google Drive.

    Two backup modes:
    - Default: Configuration data only (JSON fixtures with natural keys)
    - --full: Complete PostgreSQL database dump using pg_dump

    Uses rclone to upload to Google Drive. Creates timestamped backup files.

    Setup (first time only):
        1. Install rclone: winget install rclone.rclone
        2. Configure Google Drive: rclone config
           - Name the remote 'gdrive'
           - Follow browser auth prompts
        3. Create 'ArxII-Backups' folder in Google Drive

    Examples:
        arx backup                # Config backup to Google Drive (keeps local)
        arx backup --full         # Full database backup to Google Drive
        arx backup --local-only   # Just create local backup
        arx backup --remove-local # Upload and remove local file
        arx backup --dry-run      # Preview without uploading
    """
    backup_script = PROJECT_ROOT / "scripts" / "backup_to_gdrive.py"

    if not backup_script.exists():
        typer.echo(f"ERROR: Backup script not found at {backup_script}")
        raise typer.Exit(1)

    cmd = [sys.executable, str(backup_script)]
    if dry_run:
        cmd.append("--dry-run")
    if keep_local or local_only:
        cmd.append("--keep-local")
    if full:
        cmd.append("--full")
    if cleanup:
        cmd.append("--cleanup")

    # For local-only, we set an env var the script can check
    env = os.environ.copy()
    if local_only:
        env["ARX_BACKUP_LOCAL_ONLY"] = "1"

    result = subprocess.run(cmd, env=env, check=False)
    raise typer.Exit(result.returncode)

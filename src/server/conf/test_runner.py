"""
Custom Evennia test runner with timing information and parallel-worker compatibility.

This runner extends Evennia's EvenniaTestSuiteRunner to add:
- Timing data for individual tests (when ARX_TEST_TIMING env var is set)
- Parallel worker compatibility on Windows (spawn start method)

## Windows parallel worker issue

On Windows, multiprocessing uses the "spawn" start method: each worker boots a fresh
interpreter. Django's parallel test runner calls `django.setup()` then
`setup_test_environment()` (the bare utility function from django.test.utils) in workers.
The bare utility function does NOT call `evennia._init()`, so `evennia.SESSION_HANDLER`
stays None in workers.

When `AccountFactory()` is called in `setUpTestData`, Evennia tries to add the default
cmdset. If the cmdset import fails for any reason, Evennia tries to emit an error via
`account.msg()`, which accesses `evennia.SESSION_HANDLER.sessions_from_account()` and
crashes with AttributeError because SESSION_HANDLER is None.

The fix: subclass `ParallelTestSuite` with a custom `init_worker` that calls
`evennia._init()` AFTER `django.setup()` completes (via the base `_init_worker`).
This initializes `SESSION_HANDLER` so account creation in workers doesn't crash.
"""

import os
from pathlib import Path
import sys
import time
import unittest

from django.test.runner import ParallelTestSuite, RemoteTestRunner
from evennia.server.tests.testrunner import EvenniaTestSuiteRunner


def _arx_init_worker(*args, **kwargs) -> None:
    """
    Worker initializer for ArxParallelTestSuite.

    Wraps Django's _init_worker to also call evennia._init() in workers where
    SESSION_HANDLER would otherwise remain None (Windows spawn workers).

    Lives at module level (not as a method) because Django accesses the
    init_worker class attribute via ``self.init_worker.__func__``, which requires
    the attribute to be a bound method (not a staticmethod or plain function).
    Assigning a module-level function to a class attribute creates the required
    descriptor so that ``instance.init_worker.__func__`` resolves correctly.

    The *args/**kwargs forwarding insulates this wrapper from Django version
    drift — Django passes initargs positionally, so we forward both positional
    and keyword arguments to the base _init_worker.
    """
    from django.test.runner import _init_worker

    _init_worker(*args, **kwargs)

    # Initialize evennia in workers where SESSION_HANDLER is not already set.
    # On Linux fork workers, the parent's evennia._init() carries over via the
    # forked memory image. On Windows spawn workers, the worker is a fresh
    # interpreter and evennia is uninitialized. The SESSION_HANDLER check
    # handles both cases without needing a platform-specific branch.
    import evennia

    if evennia.SESSION_HANDLER is None:
        evennia._init()
    _install_dbholder_deepcopy_shim()
    _install_test_memory_ceiling()


def _install_test_memory_ceiling() -> None:
    """Cap the process address space so runaway allocations fail loudly (#2386).

    A runaway allocation loop (e.g. a test feeding a bare MagicMock into a
    parent-chain walk, so ``node = node.parent`` never hits None) otherwise
    consumes the whole machine: locally it swap-thrashes the devcontainer; in
    CI it OOMs the runner, which GitHub reports as a bare "runner received a
    shutdown signal" with no test failure printed. With RLIMIT_AS set, the
    loop dies at the cap with a MemoryError traceback naming the allocation
    site, and the suite reports an ordinary ERROR and keeps going.

    Tunable via ARX_TEST_MEM_LIMIT_GB (default 4; 0 disables). 4GB is sized to
    the devcontainer (7.7GB RAM — the cap must trip before the box thrashes)
    and is proven sufficient: the full shard-2 composition (1,046 tests,
    Postgres tier) completes under it. Applied per process — parallel fork
    workers inherit it; spawn workers re-apply via ``_arx_init_worker``. Never
    raises an existing tighter limit (an explicit ``ulimit -v`` wins).
    """
    try:
        import resource
    except ImportError:  # Windows: no RLIMIT support; CI (Linux) still covers this
        return

    limit_gb = float(os.environ.get("ARX_TEST_MEM_LIMIT_GB", "8"))
    if limit_gb <= 0:
        return
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    target = int(limit_gb * 1024**3)
    if hard != resource.RLIM_INFINITY:
        target = min(target, hard)
    if soft != resource.RLIM_INFINITY and soft <= target:
        return
    resource.setrlimit(resource.RLIMIT_AS, (target, hard))


def _install_dbholder_deepcopy_shim() -> None:
    """Make Evennia's DbHolder deepcopy-safe for Django's TestData descriptor (#1825).

    setUpTestData attributes are deep-copied per test, descending cached FK chains
    (sheet -> character, deed -> scene -> location). Evennia stashes a DbHolder on any
    typeclassed object whose .db/.ndb was touched, and DbHolder is un-deepcopyable —
    so any fixture whose object graph reaches a touched ObjectDB explodes,
    shard-order dependently. Share the holder on deepcopy: it is a lazy accessor
    namespace bound to the identity-mapped instance, which the copy shares anyway.
    Test-run only (installed by the runners); production never deepcopies typeclasses.
    """
    import copy

    from evennia.typeclasses.attributes import DbHolder

    # Dispatch-table entry, NOT a __deepcopy__ method: DbHolder.__getattribute__
    # routes every instance attribute lookup through the attributes manager, so a
    # class-level __deepcopy__ (and even __reduce_ex__) is unreachable — which is
    # the very reason deepcopy blows up on it. copy consults _deepcopy_dispatch
    # by exact class first, bypassing instance getattr entirely.
    copy._deepcopy_dispatch[DbHolder] = lambda x, _memo: x


class ClassTimingRemoteTestRunner(RemoteTestRunner):
    """Records how long each TestCase class takes in a parallel worker.

    CI balances its shards from these figures (tools/split_test_labels.py).
    Django's ``--durations`` cannot supply them: it leaves out ``setUpTestData``.
    Nothing is written unless ``ARX_TEST_CLASS_TIMES`` names a file.
    """

    def run(self, test):
        """Run one class's tests and append ``module, class, seconds``."""
        target = os.environ.get("ARX_TEST_CLASS_TIMES")
        first = next(iter(test), None)
        if not target or first is None:
            return super().run(test)
        start = time.monotonic()
        result = super().run(test)
        seconds = time.monotonic() - start
        kind = type(first)
        with Path(target).open("a", encoding="utf-8") as handle:
            handle.write(f"{kind.__module__}\t{kind.__qualname__}\t{seconds:.2f}\n")
        return result


class ArxParallelTestSuite(ParallelTestSuite):
    """
    ParallelTestSuite that initializes evennia in each spawn worker.

    Overrides init_worker to call evennia._init() after django.setup()
    so that SESSION_HANDLER and other evennia globals are available in workers.
    """

    init_worker = _arx_init_worker  # type: ignore[assignment]
    runner_class = ClassTimingRemoteTestRunner


class TimedEvenniaTestRunner(EvenniaTestSuiteRunner):
    """
    Custom test runner that extends EvenniaTestSuiteRunner with timing information
    and parallel worker compatibility.

    Timing is displayed when ARX_TEST_TIMING environment variable is set.
    Uses a minimal approach that doesn't interfere with result class inheritance.
    """

    parallel_test_suite = ArxParallelTestSuite

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.test_timings = []

    def setup_databases(self, **kwargs):
        """Create test databases without Evennia's per-app ``gc.collect()`` storm.

        Evennia connects ``idmapper.flush_cache`` (which ends in a full
        ``gc.collect()``) to ``post_migrate``, and Django emits that signal
        once per installed app during test-DB creation — 90+ apps here, at
        ~0.4s per collect, so the signal handler alone adds ~30s to every
        test invocation. A brand-new test DB has no stale idmapper state to
        flush per-app, so disconnect the handler for the duration and run a
        single flush at the end to preserve the post-migrate semantics.
        """
        from django.db.models.signals import post_migrate
        from evennia.utils.idmapper.models import flush_cache

        was_connected = post_migrate.disconnect(flush_cache)
        try:
            return super().setup_databases(**kwargs)
        finally:
            if was_connected:
                post_migrate.connect(flush_cache)
            flush_cache()

    def setup_test_environment(self, **kwargs):
        """Set up test environment with timing notification + the DbHolder shim (#1825)."""
        super().setup_test_environment(**kwargs)
        _install_dbholder_deepcopy_shim()
        _install_test_memory_ceiling()
        if os.environ.get("ARX_TEST_TIMING") and self.verbosity >= 2:
            print("Running tests with timing information...")
            sys.stdout.flush()

        # Set up timing tracking if requested
        if os.environ.get("ARX_TEST_TIMING"):
            self._setup_timing()

        # Always-on: align test cache semantics with production. Flushes
        # SharedMemoryModel's identity map + project-registered caches between
        # tests so Python-side caches (legitimately persistent in prod) don't
        # hold stale objects across test-transaction rollbacks. See
        # ``core.testing`` module docstring for the full rationale.
        self._setup_cache_flush()

    def _setup_timing(self):
        """Set up minimal timing tracking by patching unittest.TestCase."""
        # Store original methods
        if not hasattr(unittest.TestCase, "_original_run"):
            unittest.TestCase._original_run = unittest.TestCase.run

        # Store reference to runner instance for access in the patched method
        runner_instance = self

        def timed_run(self, result=None):
            """Run a test with timing."""
            start_time = time.time()
            test_result = unittest.TestCase._original_run(self, result)
            duration = time.time() - start_time

            # Store timing data
            test_name = (
                f"{self.__class__.__module__}.{self.__class__.__name__}.{self._testMethodName}"
            )
            runner_instance.test_timings.append((test_name, duration))

            # Only show timing info at higher verbosity
            if os.environ.get("ARX_TEST_TIMING"):
                print(f"  {test_name} ... {duration:.3f}s")
                sys.stdout.flush()

            return test_result

        # Apply the patch
        unittest.TestCase.run = timed_run

    def _setup_cache_flush(self):
        """Monkey-patch SimpleTestCase._post_teardown to flush in-memory caches.

        Patches at the SimpleTestCase level so both TestCase and
        TransactionTestCase inherit the behavior. Idempotent — re-running the
        patch is a no-op (we stash the original on the class once).
        """
        from django.test import SimpleTestCase

        if hasattr(SimpleTestCase, "_arx_original_post_teardown"):
            return  # already patched
        SimpleTestCase._arx_original_post_teardown = SimpleTestCase._post_teardown

        def patched_post_teardown(test_self):
            # User-defined post-teardown runs first so it operates on intact
            # cache state (any references it grabs are still valid).
            SimpleTestCase._arx_original_post_teardown(test_self)
            # Then flush the identity map + registered caches.
            from core.testing import flush_test_caches

            flush_test_caches()

        SimpleTestCase._post_teardown = patched_post_teardown

    def teardown_test_environment(self, **kwargs):
        """Clean up test environment and restore original methods."""
        # Print slowest tests summary if timing was enabled
        if os.environ.get("ARX_TEST_TIMING") and self.test_timings:
            self._print_slowest_tests()

        # Restore original methods if we patched them
        if hasattr(unittest.TestCase, "_original_run"):
            unittest.TestCase.run = unittest.TestCase._original_run
            delattr(unittest.TestCase, "_original_run")

        # Restore SimpleTestCase._post_teardown
        from django.test import SimpleTestCase

        if hasattr(SimpleTestCase, "_arx_original_post_teardown"):
            SimpleTestCase._post_teardown = SimpleTestCase._arx_original_post_teardown
            delattr(SimpleTestCase, "_arx_original_post_teardown")

        super().teardown_test_environment(**kwargs)

    def _print_slowest_tests(self):
        """Print the 10 slowest tests."""
        if not self.test_timings:
            return

        # Sort by duration (descending) and take top 10
        slowest = sorted(self.test_timings, key=lambda x: x[1], reverse=True)[:10]

        print("\n" + "=" * 70)
        print("10 SLOWEST TESTS")
        print("=" * 70)

        for i, (test_name, duration) in enumerate(slowest, 1):
            print(f"{i:2d}. {test_name}")
            print(f"    {duration:.3f}s")
            print()

        print("=" * 70)
        sys.stdout.flush()

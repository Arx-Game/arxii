"""
Test-specific settings for Arx II.

This file contains optimizations specifically for test runs to improve performance
while maintaining test accuracy. These settings should not be used in production.
"""

# Import all base settings
import cloudinary

from server.conf.settings import *  # noqa: F403

# Use the same Postgres database as production — Django auto-creates a
# test_<dbname> copy.  This ensures Postgres-specific features (materialized
# views, recursive CTEs, etc.) are exercised in tests.
# Use `--keepdb` with `arx test` to reuse the test DB across runs.

# Use fast password hashing for tests (tests don't need secure passwords)
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]

# The PG-tier test database is pre-built by tools/build_schema.py (schema from
# current model state + standalone SQL + seeds) and reused via --keepdb — CI
# clones it with CREATE DATABASE ... TEMPLATE, local runs build it with
# `just build-test-schema`. MIGRATE=False stops Django's create_test_db from
# replaying the migration chain on top (12+ min of pure Python model-state
# rendering; see ADR ci-schema-from-models). Migration-chain validity is
# gated by `makemigrations --check` on PRs + `just verify-regeneration` at each
# chain regeneration (ADR-4250).
DATABASES["default"].setdefault("TEST", {})["MIGRATE"] = False

# Reduce logging verbosity during tests
LOGGING["loggers"]["django.db.backends"]["level"] = "ERROR"
LOGGING["loggers"]["evennia"]["level"] = "ERROR"
LOGGING["loggers"]["django.request"]["level"] = "ERROR"

# Silence app-level INFO loggers that fire during normal operation — useful
# in production for ops visibility but pure noise in tests. Set to WARNING so
# unexpected ERROR-level events still surface.
# world.skills is set to ERROR because the noisy line is at WARNING level.
# Seed and settlement tests intentionally exercise missing content and rejected
# contracts. Their per-fixture diagnostics are useful during a focused debug run
# but can produce megabytes of CI output; errors remain visible.
for _noisy_logger, _level in [
    ("world.game_clock", "WARNING"),
    ("world.progression", "WARNING"),
    ("world.fatigue", "WARNING"),
    ("world.skills", "ERROR"),
    ("world.stories", "ERROR"),
    ("world.battles", "ERROR"),
    ("world.seeds", "ERROR"),
    ("world.areas.seeds", "ERROR"),
    # Character-draft tests intentionally exercise missing-starting-room
    # fallbacks; the model logs one ERROR per draft in those cases.
    ("world.character_creation.models", "CRITICAL"),
    # View tests intentionally inject GiftResonanceUnresolvable to verify the
    # 400 response; avoid printing the expected traceback for every worker.
    ("world.character_creation.views", "CRITICAL"),
    ("flows.emit", "ERROR"),
]:
    LOGGING["loggers"].setdefault(
        _noisy_logger,
        {"handlers": ["console"], "propagate": False},
    )
    LOGGING["loggers"][_noisy_logger]["level"] = _level

# Disable debug mode for tests to avoid debug toolbar overhead
DEBUG = False

# Register integration test package so pipeline tests run with `arx test`
INSTALLED_APPS += ["integration_tests"]  # type: ignore[name-defined]

# Disable email sending during tests
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
# A developer's .env may name staff addresses; a test that wants staff mail sets its own.
STAFF_NOTIFICATION_EMAILS = []
STAFF_ALERT_DISCORD_WEBHOOK = ""

# Tell Evennia we're in a test environment so it gracefully handles missing
# Limbo (the default home object). Without this, calls to create_object()
# fail with FK violations on db_home_id when Limbo doesn't exist (which is
# the case in fresh test DBs that haven't run Evennia's initial_setup).
TEST_ENVIRONMENT = True

# Disable external services during tests
SENDGRID_API_KEY = ""
# Cloudinary is configured on its own object, not through a Django setting: blank it so no
# test can reach a real account. A test that uploads sets a cloud name on that object.
cloudinary.config(cloud_name="", api_key="", api_secret="")

# These loggers fire ERROR-level messages only from tests that intentionally
# trigger error paths to verify production behavior. Silencing them at CRITICAL
# avoids noise without hiding any uninstrumented error in production.
# Risk: a real regression in one of these services would be silent in tests;
# mitigation is that the tests themselves assert response/exception behavior.
for _test_only_silenced, _level in [
    ("world.character_creation.services", "CRITICAL"),
    ("world.combat.services", "CRITICAL"),
    ("web.admin.services", "CRITICAL"),
    ("world.game_clock.scheduler", "CRITICAL"),
    ("web.api.exceptions", "CRITICAL"),
]:
    LOGGING["loggers"].setdefault(
        _test_only_silenced,
        {"handlers": ["console"], "propagate": False},
    )
    LOGGING["loggers"][_test_only_silenced]["level"] = _level

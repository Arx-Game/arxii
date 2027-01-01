r"""
Evennia settings file.

The available options are found in the default settings file found
here:

https://www.evennia.com/docs/latest/Setup/Settings-Default.html

We diverge slightly from Evennia's conventions. I feel very
strongly that a secret settings file is an anti-pattern: you should
never have executable code live outside of version control.

Instead, we use the 12-factor app approach of having code and configuration
be decoupled, using django-environ library to have environment-specific
settings defined in an .env file that lives outside version control.

https://www.12factor.net/
https://github.com/joke2k/django-environ
"""

import contextlib
from email.utils import formataddr, parseaddr

import environ
from evennia.settings_default import *

env = environ.Env(
    # set casting, default value
    DEBUG=(bool, False),
)

# Take environment variables from .env file
environ.Env.read_env(os.path.join(GAME_DIR, ".env"))

# False if not in os.environ because of casting above
DEBUG = env("DEBUG")

# Raises Django's ImproperlyConfigured
# exception if SECRET_KEY not in os.environ
SECRET_KEY = env("SECRET_KEY")

# Parse database connection url strings
# like psql://user:pass@127.0.0.1:8458/db
DATABASES = {
    # read os.environ['DATABASE_URL'] and raises
    # ImproperlyConfigured exception if not found
    "default": env.db(),
}

if DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql":
    DATABASES["default"]["ENGINE"] = "server.db.postgresql"
    # JIT off for every connection. Postgres compiles a statement to machine code when
    # its estimated cost passes 100,000, and joins into the partitioned Interaction
    # table pass it on an almost empty database. Compiling then costs 30-45 s for a
    # query that runs in milliseconds. The game's queries are all short.
    DATABASES["default"].setdefault("OPTIONS", {})["options"] = "-c jit=off"

# ORDER IS LOAD-BEARING (#2885, #3812). Django's get_commands() walks
# `reversed(apps.get_app_configs())` calling dict.update(), so for a command
# several apps ship, the app listed EARLIEST in INSTALLED_APPS wins. Three of
# ours ride on that: `makemigrations` (the phantom-Evennia-migration filter,
# over django_linear_migrations'), `migrate` (the generation guard), and
# `createsuperuser` (heals the row Django's version leaves without first-save
# setup — #3812; Django's own lives in django.contrib.auth, which Evennia's
# defaults list first, so core_management has to go in front of the whole
# list, not merely ahead of django_linear_migrations). Every generated
# migration depended on a phantom Evennia migration for months while our
# makemigrations silently lost this race. `core_management.tests
# .test_command_resolution` and `.test_createsuperuser` pin it — don't reorder
# without reading them.
INSTALLED_APPS = ["core_management", *INSTALLED_APPS]

INSTALLED_APPS += [
    # Enforces one migration leaf per app via a per-app max_migration.txt
    # sentinel (#991). Two parallel branches that each add a migration both
    # bump that file, so the second surfaces as a git conflict at PR time
    # instead of a silent "multiple leaf nodes" failure in the merge queue.
    "django_linear_migrations",
    "web.admin.apps.AdminConfig",  # Custom admin functionality
    "flows.apps.FlowsConfig",
    "actions.apps.ActionsConfig",
    "world.apps.ArxiiConfig",
    "behaviors.apps.BehaviorsConfig",
    "drf_spectacular",
    "cloudinary",
    "allauth",
    "allauth.account",
    "allauth.headless",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.facebook",
    "allauth.socialaccount.providers.google",
    "allauth.socialaccount.providers.discord",
    "allauth.mfa",
    # Load after allauth to override admin
    "evennia_extensions.apps.EvenniaExtensionsConfig",
    "django_htmx",
]

######################################################################
# Evennia base server config
######################################################################

# This is the name of your game. Make it catchy!
SERVERNAME = "Arx"
# Our ServerSession subclass (server/conf/serversession.py): tags the output of
# a staff console line so the web client keeps it out of the column (#3857).
# Background maintenance needs Django's connection lifecycle boundary too.
EVENNIA_SERVER_SERVICE_CLASS = "server.service.ArxServerService"

SERVER_SESSION_CLASS = "server.conf.serversession.ServerSession"
EVENNIA_ADMIN = False
# Sessions share a character (#3812, ADR-0294): a phone and a laptop on the same
# character are two windows onto one object, and it does not matter which one
# you type in. Mode 2 kicked the older session; mode 3 fans output to all of
# them. Simultaneous puppets are unlimited because the web client already opens
# one socket per character, and `who` blurs idle so alts cannot be correlated.
MULTISESSION_MODE = 3
MAX_NR_SIMULTANEOUS_PUPPETS = None
AUTO_CREATE_CHARACTER_WITH_ACCOUNT = False
# Login puppets the account's own character (durable selection, then last
# puppet, then a sole character) in Account.at_post_login. Evennia's flag
# stays off because its version puppets `_last_puppet` blindly and raises
# "The Character does not exist." when there is none.
AUTO_PUPPET_ON_LOGIN = False
IN_GAME_ERRORS = DEBUG
# Player channels are Arx models (world.channels, #3299), not Evennia ChannelDB rows.
# No stock "Public" channel is made at server start or joined at account creation.
# CHANNEL_MUDINFO stays: it is Evennia's staff connection log, not a player channel.
DEFAULT_CHANNELS = []

# Where Evennia writes server.log / portal.log / http_requests.log /
# lockwarnings.log. Env-driven (#3599): production sets LOG_DIR=/var/log/arxii
# in the EnvironmentFile (roles/secrets_vault arxii.env.j2) so the read-only
# ops account can read the files; dev and CI keep Evennia's default under
# the gamedir. Evennia derived the four file settings from ITS default at
# import, so they are recomputed here; see log_paths.py. The directory must
# already exist and be writable by the service user before this import in
# production (roles/app_deploy creates it before the first Django command).
from evennia_extensions.observability.log_paths import log_file_paths

LOG_DIR = env("LOG_DIR", default=os.path.join(GAME_DIR, "server", "logs"))
os.makedirs(LOG_DIR, exist_ok=True)
_log_files = log_file_paths(LOG_DIR)
SERVER_LOG_FILE = _log_files.server
PORTAL_LOG_FILE = _log_files.portal
HTTP_LOG_FILE = _log_files.http
LOCKWARNING_LOG_FILE = _log_files.lockwarning

# Required for django-allauth
SITE_ID = os.environ.get("SITE_ID", 1)

# Add allauth middleware
MIDDLEWARE += [
    "allauth.account.middleware.AccountMiddleware",
    "evennia.web.utils.middleware.SharedLoginMiddleware",
    # After the last middleware that can sign a request in (#5679).
    "web.banned_account.BannedAccountMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    # A write from the web page counts as input for the idle time (#5840).
    "web.web_input.WebInputMiddleware",
    # Lists the wheels a request sent to its own account in X-Wheels (#5373).
    "web.wheel_header.WheelHeaderMiddleware",
]

# Enable webclient
WEBCLIENT_ENABLED = True

# Move every port this server binds to one block (#5310): telnet on the base, web
# on base+1 (proxied to base+5), the websocket on base+2, AMP on base+6. Unset, the
# Evennia defaults stand (4000-4006). `just shot` sets it to 4100 so an agent's own
# server never shares ports with another checkout's: `arx stop` finds its server
# through AMP_PORT, so it stops only the one on these ports. Never set in production.
# An empty value (`ARX_PORT_BASE=`) counts as unset; env.int would refuse to start.
ARX_PORT_BASE = int(env.str("ARX_PORT_BASE", default="") or 0)
if ARX_PORT_BASE:
    TELNET_PORTS = [ARX_PORT_BASE]
    WEBSERVER_PORTS = [(ARX_PORT_BASE + 1, ARX_PORT_BASE + 5)]
    WEBSOCKET_CLIENT_PORT = ARX_PORT_BASE + 2
    AMP_PORT = ARX_PORT_BASE + 6

# Reject unsupported telnet framing at the Portal boundary.
TELNET_PROTOCOL_CLASS = "server.portal.telnet.ValidatedTelnetProtocol"

# Refuses banned accounts at sign-in and ends sessions on purpose (#5679)
SERVER_SESSION_HANDLER_CLASS = "server.conf.sessionhandler.ServerSessionHandler"

# The game has one connection for browsers, the websocket. Evennia also mounts one for browsers
# without websockets, which our client never uses, so that address answers 404 (#5679).
AJAX_CLIENT_CLASS = "server.portal.no_ajax_client.NoAjaxClient"

# Custom WebSocket client that reads session from cookies instead of URL parameters
WEBSOCKET_PROTOCOL_CLASS = "server.portal.secure_websocket.SecureWebSocketClient"

# Websocket keepalive (#3745, ADR-0277). An idle wss:// connection to the game
# is closed by the public edge at a measured 125.6s, with a bare TCP FIN and no
# close frame, and nothing in our chain keeps it warm on its own: autobahn's
# auto-ping defaults to off, Evennia's IDLE_TIMEOUT is -1, and Caddy sets no
# proxy timeouts. 45s puts two pings inside that window, so one lost ping does
# not cost the connection; 25s is how long a pong may take before we treat the
# link as dead and drop it ourselves. Both are seconds.
WEBSOCKET_AUTOPING_INTERVAL = 45
WEBSOCKET_AUTOPING_TIMEOUT = 25

# Portal transport diagnostics (#4009). The structured event window is bounded
# in memory and in the log sink; registration carries no authority and is only
# accepted when the browser supplies a fixed-format opaque run id. The channel
# is explicit configuration, never inferred from the hostname. Alpha/rehearsal
# default on; production/development default off unless explicitly overridden.
DEPLOYMENT_CHANNEL = env("DEPLOYMENT_CHANNEL", default="production").strip().lower()
PORTAL_DEPLOYMENT_CHANNEL = DEPLOYMENT_CHANNEL
PORTAL_DIAGNOSTICS_ENABLED = env.bool(
    "PORTAL_DIAGNOSTICS_ENABLED",
    default=PORTAL_DEPLOYMENT_CHANNEL in {"alpha", "rehearsal"},
)
PORTAL_DIAGNOSTICS_MAX_EVENTS = env.int("PORTAL_DIAGNOSTICS_MAX_EVENTS", default=10_000)
PORTAL_DIAGNOSTICS_MAX_AGE_SECONDS = env.int("PORTAL_DIAGNOSTICS_MAX_AGE_SECONDS", default=86_400)
PORTAL_DIAGNOSTICS_MAX_REGISTRATION_ATTEMPTS = env.int(
    "PORTAL_DIAGNOSTICS_MAX_REGISTRATION_ATTEMPTS", default=3
)

######################################################################
# Third-party integrations
######################################################################

# Cloudinary configuration for media storage
import cloudinary
import cloudinary.api
import cloudinary.uploader

cloudinary.config(
    cloud_name=env("CLOUDINARY_CLOUD_NAME", default=""),
    api_key=env("CLOUDINARY_API_KEY", default=""),
    api_secret=env("CLOUDINARY_API_SECRET", default=""),
)

# Bound player media uploads (#3164). DEFAULT_PLAYER_MEDIA_QUOTA_BYTES seeds
# PlayerData.media_quota_bytes for newly created rows (via a callable default,
# so existing rows keep whatever quota they were given even if this setting
# changes later). MAX_PLAYER_MEDIA_FILE_BYTES is a separate per-file cap
# enforced independently of the account's remaining quota. Both are read by
# CloudinaryGalleryService.upload_image; staff accounts bypass both checks.
DEFAULT_PLAYER_MEDIA_QUOTA_BYTES = env.int(
    "DEFAULT_PLAYER_MEDIA_QUOTA_BYTES", default=200 * 1024 * 1024
)
MAX_PLAYER_MEDIA_FILE_BYTES = env.int("MAX_PLAYER_MEDIA_FILE_BYTES", default=10 * 1024 * 1024)

# Email configuration
#
# RESEND_API_KEY is always read into a real setting: ResendAPIEmailBackend
# reads it from `settings.RESEND_API_KEY` at send time, not from `env()`
# directly (the backend has no import-time access to this file's `env`
# object).
RESEND_API_KEY = env("RESEND_API_KEY", default="")

if RESEND_API_KEY and not DEBUG:
    # Use Resend's HTTPS API for email delivery in production only.
    #
    # This used to be Django's SMTP backend against smtp.resend.com:587, but
    # the production host's upstream provider blocks outbound SMTP (587 and
    # 465, both timing out on smtp.resend.com AND smtp.gmail.com -- a
    # provider-level policy, not something in our control). That timeout
    # surfaced as an HTTP 500 on the signup endpoint, because allauth sends a
    # verification email inline with account creation. Port 443 to
    # api.resend.com is open, so ResendAPIEmailBackend sends over Resend's
    # HTTPS API instead. See ADR-0216.
    #
    # In DEBUG mode, always use the console backend instead, so no real mail
    # is sent in development -- the verification key prints to the server
    # log, where it can be extracted for manual or automated testing.
    EMAIL_BACKEND = "world.roster.email_backend.ResendAPIEmailBackend"
else:
    # Use console backend for testing when no email service configured
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
# Gmail and most other clients show a From address that has no display name as
# just its mailbox ("noreply"), so a bare address from the environment gets the
# game's name here. An operator who already supplies "Name <addr>" keeps it.
_from_email = env("DEFAULT_FROM_EMAIL", default="noreply@arx2.com")
DEFAULT_FROM_EMAIL = (
    _from_email if parseaddr(_from_email)[0] else formataddr(("Arx II", _from_email))
)
# Who gets the mail about a new roster application or a new character: addresses
# separated by commas. Empty means no staff mail (#5751).
STAFF_NOTIFICATION_EMAILS = [
    address.strip()
    for address in env("STAFF_NOTIFICATION_EMAILS", default="").split(",")
    if address.strip()
]
# The Discord webhook of the channel where staff hear about urgent things, such as a
# character application (#6242). Anybody who has the address can post there, so it is
# a secret. Empty means no alerts.
STAFF_ALERT_DISCORD_WEBHOOK = env("STAFF_ALERT_DISCORD_WEBHOOK", default="")
# Prod renders SITE_URL (and FRONTEND_URL) into the EnvironmentFile from the
# deployed web FQDN (infra/ansible/roles/secrets_vault), so this default only
# reaches a dev box whose .env leaves it unset. It used to be the Arx I domain.
SITE_URL = env("SITE_URL", default="https://play.arx2.com")

# systemd writes this file when a shutdown/reboot is scheduled and removes it on
# cancel; world.downtime derives the automatic-reboot announcement from it (#3194).
SCHEDULED_SHUTDOWN_FILE = env("SCHEDULED_SHUTDOWN_FILE", default="/run/systemd/shutdown/scheduled")

# Idmapper cache ceiling in MB (#3200). Stated explicitly rather than inherited.
#
# We used to take Evennia's settings_default value of 400 silently. That is a
# number nobody chose, on a box nobody measured it against, guarding the failure
# mode most likely to take this game down: Arx I ran on the 8 GB plan and
# SharedMemoryModel consumed all of it on a regular basis. Arx II runs on 4 GB
# with Postgres co-resident, and leans HARDER on the identity map (cached_property
# handlers hang off model instances throughout world/).
#
# 400 is kept as the value, now on purpose: idle Server RSS on prod measured
# ~156 MB (2026-08-16, no players, no content), so 400 leaves real working room
# while capping growth at roughly a tenth of the box. Raise it only with a
# measurement, and move offbox_rss_warn_mb (roles/offbox_alerting) up with it —
# the heartbeat alert must stay above this ceiling or routine flushes page us.
#
# How the ceiling is enforced, and its limits: Evennia's server_maintenance()
# runs every minute and calls conditional_flush, which flushes only when the
# cache count is above an estimated maximum AND RSS is already above 90% of this
# value. It is a last-ditch brake, not a governor. The cache-size estimate is
# openly a guess (`Ncache = |RMEM - 35.0| / 0.0157`, "empirically estimated from
# usage tests"), and a flush frees only what nothing else references — a
# module-level registry or long-lived service pinning instances defeats it.
# That is why #3200 pairs this with an external RSS alert instead of trusting it.
IDMAPPER_CACHE_MAXSIZE = env.int("ARXII_IDMAPPER_CACHE_MAXSIZE", default=400)

# Sample world content in the dev seeders (#2698). OFF by default.
#
# ``seed_dev_database()`` (the admin "Big Button") is mandatory — it is the only
# source of the game's mechanical spine (CheckRank, ResultChart, CheckOutcome,
# ConsequencePool, ActionTemplate, PointConversionRange, Pronouns, Heritage),
# none of which live in the content repo. But the same seeders also invented
# *named world content* — "House Veyrane PLACEHOLDER", "Great Archive
# Librarian", sample Beginnings/StartingAreas/Techniques — which
# ``export_to_content_repo`` then captured as though it were authored. That is
# how "Commoner", "Noble", "Arx City" and "Luxen Port" reached the content repo.
#
# With this off (the default), the Big Button seeds config only and invents no
# named content. Maintainers keep it off and author in the content repo. It
# exists for a future clone that has no content repo and needs a starter set;
# see #2698 for why that path is not yet complete.
SEED_SAMPLE_CONTENT = env.bool("ARXII_SEED_SAMPLE_CONTENT", default=False)

# Sentry error/performance monitoring (#2236 Phase 5). Optional: an empty DSN
# disables it entirely (dev/rehearsal have none), matching the ops dashboard's
# `sentry_dsn_configured` probe in `web/admin/tuning/tech_health.py`, which reads
# the same `SENTRY_DSN` env var. Deliberately separate from the bespoke, no-SaaS
# `SystemErrorReport` path (#1164, `world/player_submissions/services.py`) - that
# system stays player-facing and DB-backed by design; Sentry here is for
# ops/dev-facing infra-level error and performance telemetry.
SENTRY_DSN = env("SENTRY_DSN", default="")
if SENTRY_DSN:
    import sentry_sdk  # deferred so DSN-less envs pay zero import cost

    from evennia_extensions.observability.release import loaded_release
    from evennia_extensions.observability.sentry_twisted import install_sentry_log_observer

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        # PII off by design - player privacy is content-boundaries ADR territory.
        # This flag withholds cookies, the logged-in user block and IP-shaped
        # headers. It does NOT withhold request bodies (the SDK sends bodies up
        # to max_request_body_size regardless), hence the explicit "never"
        # below (#3599). Local variables in tracebacks stay on: they are most
        # of a traceback's value, and the SDK's scrubber blanks password/token/
        # cookie/IP-named values by name.
        send_default_pii=False,
        max_request_body_size="never",
        # Low sample rate: performance tracing is a sampling signal, not a full log.
        traces_sample_rate=float(env("SENTRY_TRACES_SAMPLE_RATE", default="0.05")),
        environment=env("SENTRY_ENVIRONMENT", default="production"),
        # The commit this process loaded, read from the checkout at startup. A
        # reloaded Server inherits the Portal's environment, so an env value
        # would name the commit from the Portal's last start (#5364).
        release=loaded_release(),
    )
    # Evennia's own log_err/log_trace never reach Sentry's stdlib logging
    # integration (they go through Twisted). This forwards them (#3599).
    install_sentry_log_observer()

# GitHub issue filing (#1164) — staff can file a public issue from a player bug
# report or an auto-captured error. Repo + token are env-configured; an empty
# token disables the feature (the API surfaces it as unavailable rather than 500ing).
GITHUB_ISSUE_REPO = env("GITHUB_ISSUE_REPO", default="Arx-Game/arxii")
GITHUB_ISSUE_TOKEN = env("GITHUB_ISSUE_TOKEN", default=env("GH_TOKEN", default=""))

# Days a soft-deleted, non-lore-critical ItemInstance lingers (recoverable)
# before the daily cleanup hard-deletes it (#1025).
ITEM_SOFT_DELETE_GRACE_DAYS = env.int("ITEM_SOFT_DELETE_GRACE_DAYS", default=30)

# Fall-impact magnitude per elevation level descended during a plummet (#1228).
# The Plummeting ConditionInstance's severity accumulates one per round of
# descent; at impact, damage = severity * this value, routed through the
# standard survivability pipeline (deal_harm).
FALL_IMPACT_PER_LEVEL = env.int("FALL_IMPACT_PER_LEVEL", default=5)

# Max ESTABLISHED personas (durable, reputation-bearing alter egos) a player may
# create per character via the designed creation flow (#1127). Staff bypass it.
# TEMPORARY masks are not capped here (throwaway). PLACEHOLDER magnitude.
MAX_ESTABLISHED_PERSONAS_PER_SHEET = env.int("MAX_ESTABLISHED_PERSONAS_PER_SHEET", default=5)

# Max number of exits directions to a room will go through (#2163, #6062).
# Cross-Area BFS routing (#2223) has no separate Area-to-Area adjacency scoping —
# the exit graph alone is the connectivity, so this hop cap is the sole cost/reach
# bound against a pathological/disconnected-but-still-searched graph.
TRAVEL_MAX_HOPS = env.int("TRAVEL_MAX_HOPS", default=50)

# Overworld travel (#1855) — AP cost per IC hour of travel.
AP_PER_IC_HOUR = env.int("AP_PER_IC_HOUR", default=2)
# Overworld travel (#1855) — max hubs in a computed route.
OVERWORLD_MAX_HOPS = env.int("OVERWORLD_MAX_HOPS", default=20)

# Flat copper cost to install a portal anchor (e.g. a magic mirror) in a room
# the installer owns or has tenancy in (#2222). Deliberately cheap — a token
# cost, not a Project-scale grind (issue #2222 Decision 4).
PORTAL_ANCHOR_INSTALL_COST = env.int("PORTAL_ANCHOR_INSTALL_COST", default=5000)

# Character slots (#3996): how many characters a non-staff account may hold at
# once before it must freeze or give one up. Baseline for every account; staff
# grant more per account through PlayerData.extra_character_slots. Counted by
# world.roster.services.slots, the only place that counts.
CHARACTER_SLOTS_BASELINE = env.int("CHARACTER_SLOTS_BASELINE", default=4)

# Web frontend base URL — the React app's origin. Referenced by allauth's
# headless redirect config below, CSRF_TRUSTED_ORIGINS, and telnet-side
# signposts (connection screen, characterless post-login message; #2122)
# so telnet players always have a pointer to the web front door.
FRONTEND_URL = env("FRONTEND_URL", default="http://localhost:3000")

# Django Allauth configuration
AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

# Telnet-side account creation is closed alongside the web signup gate (#3054) —
# `create` is the only other account-creation door besides the web signup form,
# which the ArxAccountAdapter.is_open_for_signup override gates separately.
NEW_ACCOUNT_REGISTRATION_ENABLED = False

# Allauth settings
ACCOUNT_ADAPTER = "evennia_extensions.adapters.ArxAccountAdapter"
SOCIALACCOUNT_ADAPTER = "evennia_extensions.social_adapters.ArxSocialAccountAdapter"
MFA_ADAPTER = "evennia_extensions.mfa_adapter.ArxMFAAdapter"
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
# Without a prefix allauth falls back to "[<Site.name>] ", and the only row in
# Django's sites table is the framework default "example.com". The stock body
# templates read that same row; their overrides live in
# src/web/templates/account/email/. Same prefix the roster mail already uses.
ACCOUNT_EMAIL_SUBJECT_PREFIX = "[Arx II] "
ACCOUNT_LOGIN_METHODS = {"username", "email"}  # Support both username and email login
ACCOUNT_SIGNUP_FIELDS = ["email*", "username*", "password1*", "password2*"]
LOGIN_URL = "/login"  # the React page; the admin redirects here (#3591)
LOGIN_REDIRECT_URL = "/"
ACCOUNT_LOGOUT_REDIRECT_URL = "/"
ACCOUNT_EMAIL_CONFIRMATION_AUTHENTICATED_REDIRECT_URL = FRONTEND_URL + "/login?verified=true"

# Account settings surface (#3591). One email per account: a change adds a
# pending second address that replaces the first once verified.
ACCOUNT_CHANGE_EMAIL = True
# allauth only raises its reauthentication 401 inside the email flows when this
# is on (it defaults to off); the MFA flows raise it unconditionally.
ACCOUNT_REAUTHENTICATION_REQUIRED = True
# "Your password / email was changed" mail, best-effort via ArxAccountAdapter.send_mail.
ACCOUNT_EMAIL_NOTIFICATIONS = True

# Two-factor authentication (#3591, ADR-0266): opt-in, never required.
MFA_SUPPORTED_TYPES = ["totp", "recovery_codes"]  # no WebAuthn/passkeys in v1
MFA_TOTP_TOLERANCE = 1  # accept the previous and next 30s step (clock drift)
# allauth's default interlock stops a 2FA account from changing its email and an
# account with a pending change from enrolling. Verification is mandatory before
# login completes, and email changes are reauth-gated, so the interlock's threat
# (an unverified signup enabling 2FA to lock out the real owner) cannot occur here.
MFA_ALLOW_UNVERIFIED_EMAIL = True
MFA_TOTP_ISSUER = "Arx II"
# Fernet key(s) for TOTP secrets and recovery-code seeds (ADR-0267). Comma-separated,
# first key current; rotation is prepend, deploy, re-encrypt, drop. Required, like
# SECRET_KEY: losing it locks every 2FA user out until staff reset them.
MFA_SECRETS_KEY = env("MFA_SECRETS_KEY")

# Django-allauth headless configuration
HEADLESS_ONLY = True  # Use headless API mode with custom email verification
# allauth can also mount sign-in URLs for phone apps, which use a token and not the browser's
# cookie. We have no such app. Adding "app" here needs a ban check of its own (#5679).
HEADLESS_CLIENTS = ("browser",)
HEADLESS_FRONTEND_URLS = {
    "account_confirm_email": FRONTEND_URL
    + "/verify-email/{key}",  # Go to frontend, which will call API
    "account_reset_password": FRONTEND_URL + "/reset-password",
    "account_reset_password_from_key": FRONTEND_URL + "/reset-password/{key}",
    "account_signup": FRONTEND_URL + "/register",
}

# Social auth providers
SOCIALACCOUNT_PROVIDERS = {
    "facebook": {
        "METHOD": "oauth2",
        "SDK_URL": "//connect.facebook.net/{locale}/sdk.js",
        "SCOPE": ["email"],
        "AUTH_PARAMS": {"auth_type": "reauthenticate"},
        "INIT_PARAMS": {"cookie": True},
        "FIELDS": [
            "id",
            "first_name",
            "last_name",
            "middle_name",
            "name",
            "name_format",
            "picture",
            "short_name",
            "email",
        ],
        "EXCHANGE_TOKEN": True,
        "VERIFIED_EMAIL": False,
        "VERSION": "v18.0",
        "APP": {
            "client_id": env("FACEBOOK_APP_ID", default=""),
            "secret": env("FACEBOOK_APP_SECRET", default=""),
        },
    },
    "google": {
        "SCOPE": ["profile", "email"],
        "AUTH_PARAMS": {"access_type": "online"},
        "VERIFIED_EMAIL": True,  # Google emails are verified
        "APP": {
            "client_id": env("GOOGLE_CLIENT_ID", default=""),
            "secret": env("GOOGLE_CLIENT_SECRET", default=""),
        },
    },
    "discord": {
        "SCOPE": ["identify", "email"],
        "VERIFIED_EMAIL": True,  # Discord requires email verification for accounts
        "APP": {
            "client_id": env("DISCORD_CLIENT_ID", default=""),
            "secret": env("DISCORD_CLIENT_SECRET", default=""),
        },
    },
}

######################################################################
# Django REST Framework configuration
######################################################################

# Account-wide menu reads. LocMemCache histories are approximate and process-local.
TARGET_MENU_ACCOUNT_RATE = "120/min"
# Sign-up lookups made before signing in, per caller address (#5692).
ACCOUNT_LOOKUP_RATE = "10/min"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
    ],
    "EXCEPTION_HANDLER": "web.api.exceptions.custom_exception_handler",
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    # Paginate every list endpoint by default (2026-07 audit) — a ViewSet must
    # explicitly `pagination_class = None` to return a bare array. See ADR-0138
    # and web/api/pagination.py.
    "DEFAULT_PAGINATION_CLASS": "web.api.pagination.DefaultPagination",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Arx API",
    "DESCRIPTION": "API for the Arx web interface",
    "VERSION": "0.1.0",
    "SCHEMA_PATH_PREFIX": r"/api/",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "POSTPROCESSING_HOOKS": [
        "drf_spectacular.hooks.postprocess_schema_enums",
    ],
    # Several models share a `visibility` field name with different choice
    # sets; without an override spectacular emits hash-suffixed collision
    # names (e.g. VisibilityBe1Enum) that churn whenever a new collision
    # appears. Pin ours explicitly.
    "ENUM_NAME_OVERRIDES": {
        "MissionVisibilityEnum": "world.missions.constants.MissionVisibility.choices",
        # A thread's `target_kind` shows on its list row and on its own page (#6123); pinned
        # so it is not a hash-suffixed name.
        "ThreadTargetKindEnum": "world.magic.constants.TargetKind.choices",
        # Several serializers expose a `category` field from the same NarrativeCategory
        # choices (NarrativeMessage, NarrativeMessageDelivery, UserCategoryMute); without
        # this, spectacular emits a hash-suffixed collision name (CategoryF17Enum) that
        # churns whenever a new `category` field appears. Pin it (#1522).
        "NarrativeCategoryEnum": "world.narrative.constants.NarrativeCategory.choices",
        # ConsentMode is shared by SocialConsentCategoryRule.mode AND, since #2170,
        # SocialConsentCategory.default_mode. Without a pin, spectacular splits them into a
        # field-named enum plus a hash-suffixed collision name (Mode447Enum) that churns.
        "ConsentModeEnum": "world.consent.constants.ConsentMode.choices",
        # Staff edit mode's tie `direction` (#4229) shares its field name with the
        # standing declarations' favor/disfavor `direction`; pinned so neither is renamed.
        "StaffTieDirectionEnum": "world.character_sheets.types.StaffTieDirection.choices",
        "DirectionEnum": "world.societies.constants.StandingDirection.choices",
        # An NPC preference's likes/dislikes `valence` (#4418) collides with other
        # `valence` fields; pinned so it is not a hash-suffixed name (ValenceAf9Enum).
        "PreferenceValenceEnum": "world.npc_services.models.PreferenceValence.choices",
        # An NPC loan's `status` (#4418) collides with other `status` fields; pinned likewise.
        "NPCLoanStatusEnum": "world.roster.constants.NPCLoanStatus.choices",
        # A channel subscription's `notification_level` (#3299) collides with the
        # achievements one; both pinned so neither becomes NotificationLevel29bEnum.
        "NotificationLevelEnum": "world.achievements.constants.NotificationLevel.choices",
        "ChannelNotificationLevelEnum": (
            "world.channels.constants.ChannelNotificationLevel.choices"
        ),
        # The clock history's `change` (#5248) shares its field name with the standoff
        # profile change's `change`; both pinned so the standoff one keeps the name
        # ChangeEnum instead of becoming StandoffProfileChangeChangeEnum.
        "ClockChangeEnum": "world.game_clock.constants.ClockChange.choices",
        # A draft striking feature's `quality` (#5283) shares its field name with a battle
        # unit template's troop `quality`; both pinned so the troop one keeps the name
        # QualityEnum instead of becoming BattleUnitTemplateQualityEnum.
        "StrikingQualityEnum": "world.forms.constants.StrikingQuality.choices",
        "QualityEnum": "world.battles.constants.UnitQuality.choices",
        # The place warnings' `stage` and `place_hint_stage` (#3771), pinned so neither
        # collides with another `stage` field's choices.
        "PlaceStageEnum": "world.magic.constants.PlaceStage.choices",
        # A path's numbered `stage` keeps the name it had before the one above.
        "StageEnum": "world.classes.models.PathStage.choices",
        "ChangeEnum": "world.standoffs.constants.ProfileChange.choices",
        # A help text version's `field` (#5346) shares its field name with the profile text
        # version's `field`; both pinned so the profile one keeps the name FieldEnum instead
        # of becoming ProfileTextVersionFieldEnum.
        "HelpTextFieldEnum": "world.help.constants.HelpTextField.choices",
        "FieldEnum": "world.character_sheets.types.ProfileTextField.choices",
        # A mission option's `difficulty_word` (#5405) uses the six difficulty choices
        # under a third field name; pinned so the shared enum keeps its name.
        "DifficultyChoiceEnum": "world.scenes.action_constants.DifficultyChoice.choices",
        # A story's, a stake's and a mission's `scope` share the ImpactTier ladder, and a
        # canon review's `tier` repeats it; pinned so none becomes a hash-suffixed name
        # (Scope0b3Enum, Tier0b3Enum) now that no field is called `impact_tier`.
        "ImpactTierEnum": "world.societies.constants.ImpactTier.choices",
    },
}

# Patch django-filter 2.4.0 compatibility with Django 5.2.
# Django 5.2 replaced ChoiceField._set_choices/_get_choices with a property decorator.
# django-filter 2.4.0 (pinned by Evennia) still calls super()._set_choices() which no longer
# exists. This monkey-patch provides the missing method so schema generation and filter
# instantiation don't crash.
try:
    from django.forms.fields import ChoiceField as _DjangoChoiceField

    if not hasattr(_DjangoChoiceField, "_set_choices"):

        def _compat_set_choices(self, value):
            self._choices = self.widget.choices = value

        def _compat_get_choices(self):
            return self._choices

        _DjangoChoiceField._set_choices = _compat_set_choices  # type: ignore[attr-defined]  # noqa: SLF001
        _DjangoChoiceField._get_choices = _compat_get_choices  # type: ignore[attr-defined]  # noqa: SLF001
except Exception:  # noqa: BLE001, S110
    pass  # If API changed, skip silently

######################################################################
# Test configuration
######################################################################

# Custom test runner with timing information
TEST_RUNNER = "server.conf.test_runner.TimedEvenniaTestRunner"

######################################################################
# Logging configuration
######################################################################

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{levelname}] {asctime} {name} {process:d} {thread:d} {message}",
            "style": "{",
        },
        "simple": {
            "format": "[{levelname}] {name}: {message}",
            "style": "{",
        },
        # Evennia's Twisted file observer already writes its own level marker
        # on every server.log line, so the bridge formatter must not duplicate
        # it; the logger name stays because Evennia overwrites the namespace
        # slot (#3599).
        "bridge": {
            "format": "{name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
        # Re-emits every record into Twisted's log so it lands in server.log
        # (#3599). In production twistd has no stdout, so without this the
        # console handler's output is discarded.
        "twisted_bridge": {
            "class": "evennia_extensions.observability.log_bridge.TwistedLogHandler",
            "formatter": "bridge",
        },
    },
    "root": {
        "handlers": ["console", "twisted_bridge"],
        "level": "INFO",
    },
    "loggers": {
        "django": {
            "handlers": ["console", "twisted_bridge"],
            "level": "INFO",
            "propagate": False,
        },
        "django.request": {
            "handlers": ["console", "twisted_bridge"],
            "level": "ERROR",
            "propagate": False,
        },
        "django.db.backends": {
            "handlers": ["console", "twisted_bridge"],
            "level": "WARNING",
            "propagate": False,
        },
        "world": {
            "handlers": ["console", "twisted_bridge"],
            "level": "INFO",
            "propagate": False,
        },
        "evennia": {
            "handlers": ["console", "twisted_bridge"],
            "level": "INFO",
            "propagate": False,
        },
        # sentry_sdk's own logger (dedupe "dropped duplicated event" INFO lines,
        # one per traceback line) must not be bridged into server.log (#3599).
        "sentry_sdk": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}

######################################################################
# Development environment configuration
######################################################################

# CSRF trusted origins - configurable via environment
CSRF_TRUSTED_ORIGINS = []

# Always allow local development
if DEBUG:
    CSRF_TRUSTED_ORIGINS.extend(
        [
            "http://localhost:5173",  # Vite dev server
            "http://127.0.0.1:5173",
            f"http://localhost:{env('DJANGO_PORT', default='4001')}",
        ],
    )

# Add frontend URL if specified (for ngrok, production domains, etc.)
# Kept as its own env() lookup (default="") rather than settings.FRONTEND_URL:
# FRONTEND_URL defaults to http://localhost:3000, but CSRF_TRUSTED_ORIGINS should
# only gain an entry when the operator has explicitly configured a frontend URL.
frontend_url = env("FRONTEND_URL", default="")
if frontend_url:
    CSRF_TRUSTED_ORIGINS.append(frontend_url)

# Add any additional trusted origins from environment
additional_origins = env("CSRF_TRUSTED_ORIGINS", default="")
if additional_origins:
    # Support comma-separated list
    CSRF_TRUSTED_ORIGINS.extend(
        [url.strip() for url in additional_origins.split(",") if url.strip()],
    )

######################################################################
# Custom admin site configuration
######################################################################

# Replace the default admin.site with our custom ArxAdminSite globally.
# This ensures all admin.register() calls throughout the codebase
# (including Evennia's built-in registrations) use our custom site.
#
# TIMING: This replacement happens at settings.py import time, which occurs
# BEFORE Django's admin.autodiscover() runs (autodiscover happens during URL
# resolution). Therefore, all @admin.register() decorators in admin.py files
# will use our custom site without requiring any changes to those files.
#
# Note: The imports below are absolute imports per project standards.
from django.contrib import admin

from web.admin import arx_admin_site

admin.site = arx_admin_site
admin.sites.site = arx_admin_site

######################################################################
# Production hardening overlay (optional)
######################################################################

# Rendered by Ansible (roles/django_hardening) on the prod box ONLY —
# gitignored (src/server/.gitignore), absent in dev/CI, so this import is a
# no-op everywhere except the production host. It contains NO secret VALUES
# (only env-reads via os.environ, sourced from the secrets_vault
# EnvironmentFile, plus a handful of prod-only booleans/lists that env()
# alone can't express — DEBUG, ALLOWED_HOSTS, cookie/proxy/SSL toggles,
# WEBSOCKET_CLIENT_URL, rate limits). SECRET_KEY, DATABASE_URL, the
# Cloudinary trio, RESEND_API_KEY, FRONTEND_URL, and SITE_URL are all
# already handled above by this file's own env() reads against that same
# EnvironmentFile — nothing here re-derives them. Importing LAST (star
# import, so anything it sets simply overrides the dev default set above)
# does NOT violate this file's stance against a secret-VALUES file living
# outside version control (see the module docstring) — it's an env-driven
# overlay, same 12-factor contract as the rest of this file.
with contextlib.suppress(ImportError):
    import server.conf.secret_settings as _secret_settings

    _public_names = (name for name in dir(_secret_settings) if not name.startswith("_"))
    globals().update({name: getattr(_secret_settings, name) for name in _public_names})

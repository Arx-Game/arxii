# Server - Evennia Configuration

Evennia server configuration and customization. Contains settings and hooks for integrating Arx II systems with Evennia framework.

## Key Directories

### `conf/`
- **`settings.py`**: Main Django/Evennia configuration file
- **`at_initial_setup.py`**: Server initialization hooks
- **`at_server_startstop.py`**: Server startup/shutdown hooks
- **`cmdparser.py`**: Command parsing configuration
- **`connection_screens.py`**: Login/connection screen customization
- **`lockfuncs.py`**: Custom lock function definitions
- **`secret_settings.py`**: Environment-specific secret settings
- **`test_settings.py`**: Testing configuration overrides
- **`web_plugins.py`**: Web interface plugin configuration

### `logs/`
- Default runtime log location (`settings.LOG_DIR`, env-driven; production uses `/var/log/arxii`)
- Channel logs, HTTP request logs, server logs

## Key Files

### `conf/settings.py`
- Environment-based configuration using .env file
- Third-party integrations (Cloudinary, django-allauth)
- Database configuration
- App registration for all world/ and core systems
- Security settings and CORS configuration

### `conf/at_initial_setup.py`
- Database initialization on first server start
- Default data creation and system setup

### `conf/web_plugins.py`
- Custom web interface plugins
- Integration with React frontend
- API endpoint configuration

## Configuration Features

- **Environment Variables**: All secrets and configurable settings via .env
- **12-Factor App Principles**: Proper configuration management
- **Third-Party Integration**: Cloudinary, social auth, email services
- **Development/Production**: Different settings for different environments

## Integration Points

- **World Apps**: Registers all game-specific Django apps
- **Flow System**: Configures flow execution environment
- **Web Interface**: Bridges Evennia and React frontend
- **Security**: CORS, authentication, and permission configuration

## The `text_frame_options` seam (#3857, #3933)

`conf/serversession.py:ServerSession.data_out` (wired by `SERVER_SESSION_CLASS`) is the
one place a per-session tag reaches a `text` frame. While `session.ndb.text_frame_options`
holds a dict, every `text` frame leaving that session carries those options merged into
its own. `merge_text_options` coerces a bare string to Evennia's `(text, {options})`
tuple form, and **the frame's own keys win** over the session's, so an option a command
already set (#3856's `type`) survives the merge.

The slot has two writers, so both save the previous value and restore it in a `finally`,
and both merge rather than replace:

- `conf/inputfuncs.py:text` sets `{"console": True}` for a line the web composer's
  Commands mode sends (`console=True` on the inbound frame). The client routes tagged
  frames to its console sheet, never the column.
- `typeclasses/characters.py:Character.at_post_puppet` sets `{"on_entry": True}` around
  the joining session's own `look`. The web client drops that frame because the room
  panel already shows the room; telnet still prints the entry look. Merging is what
  keeps a console-mode `@ic` tagged `console` on that look as well.

Command execution is synchronous for the commands this exists for. Output a command
schedules for later is not tagged and lands where it always did. The option keys live in
`core/wire_options.py:TextFrameOption`, never as free strings (ADR-0306).
Tests: `web/tests/test_console_capture.py`.

## Ending a session on purpose (#5679)

Code that ends a player's session calls
`evennia.SESSION_HANDLER.end_session(session, line, reason)`
(`conf/sessionhandler.py`), never a bare `disconnect`: the web client reconnects after any
close whose reason it does not know. A new reason needs a member in the client's
`SERVER_QUIT_CLOSE_REASONS` and in `web/tests/test_quit_close_reason_parity.py`.

## The `puppet` inputfunc (#3933)

`conf/inputfuncs.py:puppet` is the web client's puppet handshake. The client sends
`["puppet", [], {"character": <name>}]` on every socket open, in place of the `@ic <name>`
text line it used to send, and the inputfunc reaches the same idempotent
`Account.puppet_character_in_session`. It sends no text of its own:

- **Success** is the `puppet_changed` broadcast that puppeting already emits. The client
  treats a `puppet_changed` naming this socket's character as its confirmation.
- **Refusal** is `session.msg(command_error={"error": <reason>, "command": "puppet"})`,
  the existing `command_error` frame shape, which the client toasts. Three refusals
  reach it: no account on the session, a missing or blank `character`, and a name that is
  not exactly one of `account.get_available_characters()`.

`@ic` stays the telnet spelling and is unchanged.

## Sends from a web request go through the reactor thread (#3771)

Django views run in Evennia's web thread pool, and Twisted's transport and AMP
objects are not thread safe. `amp_client.py:ArxAMPServerClientProtocol.data_to_portal`
is the one method every Server send to the Portal passes through (`msg()` and admin
operations such as disconnect and session sync). Off the reactor thread it pickles the
payload on the caller's thread, queues the send with `reactor.callFromThread` and
returns None. On the reactor thread, or with no running reactor (tests, management
commands), it sends at once, as Evennia does. `ArxServerService.register_amp` installs
the protocol, because Evennia's factory ignores `AMP_CLIENT_PROTOCOL_CLASS`. Only the
Server loads this code, so the deploy's normal `evennia reload` picks it up.
Tests: `server/tests/test_amp_reactor_thread.py`.

Timers follow the same rule. The reactor's timer list is not thread safe, and a REST
action dispatch (travel, a servant fetch, a meal or bath) runs on a web thread, so that
code imports `delay` and `cancel` from `server/reactor_timers.py`. Off the reactor
thread both are queued with `reactor.callFromThread`, and `delay` returns None, so a
callback that may be stopped also checks a token. `commands/evennia_overrides/
cmdset_handler.py` calls `reactor.callLater` directly and no typeclass installs it (it
re-sends the commands frame on a cmdset change, #108; if it is ever installed, arm its timer
through `reactor_timers.delay`). The Sentry log observer
(`evennia_extensions/observability/sentry_twisted.py`) runs on whichever thread logged the
error, so off the reactor thread it queues its flush timer with `reactor.callFromThread`
(#5363). Tests: `server/tests/test_web_timers_reactor_thread.py`,
`evennia_extensions/observability/tests/test_sentry_twisted.py`.

## A browser close with no status code ends the session (#5363)

The web client's "Disconnect Character" calls `WebSocket.close()` with no argument, which
sends a close frame with an empty body. Evennia's `WebSocketClient.onClose` ends the session
only for codes 1000 and 1001 and keeps any other code as a dropped link (so a reconnect can
reuse the old session). An empty close reached that branch, so the Portal never told the
Server: the character stayed logged in and left only when the Server next wrote to the dead
socket, for example another player's pose in the room. `SecureWebSocketClient.onClose`
(`portal/secure_websocket.py`) reports a clean close with no code as 1000. A 4000 wake-resume
close and a 1006 drop still keep the session. This is Portal-loaded code: a full Portal
restart is required, and the deploy fingerprint covers `src/server/portal`. Tests:
`server/portal/tests/test_websocket_close.py`.

## The web port closes before a reloading Server's main loop ends (#5364)

During a reload the Portal starts the replacement Server as soon as the old one's AMP
link drops, and the replacement binds the web port (`WEBSERVER_PORTS`, 4005 in
production) about five seconds later. Evennia's `WSGIWebServer.stopService` used to drop
the Deferred that fires when its socket closes. The reactor then ended its main loop
before the close ran, and the old process held the port until it exited. When that exit
was slow, the replacement failed with `CannotListenError` (Sentry ARX2-5; three times in
November, each recovered by `arxii-reload`).

`ArxServerService.stopService` now closes each web port itself and returns those
Deferreds, so the reactor keeps running until every socket is closed. Twisted logs
`(TCP Port 4005 Closed)` in `server.log` on every shutdown; before this fix that line
never appeared. Tests: `server/tests/test_reload_listener.py`.

## Telnet framing at the Portal boundary

`TELNET_PROTOCOL_CLASS` selects `server.portal.telnet.ValidatedTelnetProtocol`.
It checks command framing before calling Evennia's receive wrapper, closes a
connection on an unsupported command, and ignores further input while it closes.
A warning contains no input bytes. Valid streams still use the complete Evennia
receive path, including window-size sync and Twisted's option negotiation.
The preflight starts from Twisted's current state on every packet; when upgrading
Twisted, compare its framing transitions and run `server.portal.tests.test_telnet`.
This is Portal-loaded code: a full Portal restart is required. The deploy
fingerprint covers `src/server/portal` and `TELNET_` settings.

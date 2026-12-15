# Actions — Self-Contained Game Actions

Reference detail for this folder is in `REFERENCE.md` beside this file (the catalogue of action
definitions, the SCENE_ADAPTIVE dispatch flow, the prerequisite implementations, the persona menu, the
enhancement models); the system docs are indexed in `docs/systems/INDEX.md`.

The action layer is the core unit of game behavior. Each action owns its full
lifecycle: prerequisites, execution, and events. Both telnet commands and the
web dispatcher call `action.run()` — the action handles everything.

## Architecture

```
Web:    frontend → websocket → action dispatcher → action.run()
Telnet: text → command.parse() → command.func() → action.run()
```

Actions call service functions directly (from `flows/service_functions/`).
They do not use the command system, dispatchers, or handlers.

## Key Files

The file-by-file catalogue is in `REFERENCE.md` ("Key Files"). These are the rules from it that a change must respect.

**`kwarg_parsing.py`** (#4418): `truthy_kwarg(value)`. A yes/no kwarg arrives as a JSON bool on the web and a string on telnet; every action that takes one reads it through this, never `bool(...)`. `id_kwarg(value)` (#5403) reads an id the same way: an int or typed digits, else None.

`ActionTemplate.objects.for_action(key=, name=)` is the one lookup: by key, and by the seeded name only for a row that holds no key. `Action.resolve_action_template()`, `registry.social_action_for_template(template)`, the social action seeder and the consent seeder use it, so the name a player reads is free to change ("Calm" is `restore_sense`). Never find a template by its name in new code.

A target's consent settings close a social action to a sender through one decision, `social_action_closed_to_sender`, asked by the request service, by `SocialConsentPrerequisite` and by the persona menu (#5412).

Check context on a roll (`scene_checks.py`):

**the check context on a roll (#5381):** an action that rolls for its player takes three kwargs, named the same on every path: `tag_goal_id`, `tag_quirk_id` and `spend_reverie`.

`PlaceChallengeAction` (`situations.py`):

Band-shift resolution + bounds live in `actions/definitions/gm_shift.py`, shared with `InvokeCatalogCheckAction` — do NOT re-derive them.

`LookAction` and `GlanceAction` (`perception.py`):

Every refused target, absent, concealed or an unanswered persona, gets one message that never says why. `look` declares its target as an input, so it answers `'<what was typed, or the label the web showed>' not found.`; `glance` answers `LOOK_NOT_VISIBLE_MESSAGE` (`actions.constants.CANNOT_SEE_THEM_MESSAGE`).

  **An action does not reach a character through a face not worn now (#5403).** `Action.check_availability`
  asks `persona_answers_for` for every kwarg named in `Action.persona_target_kwargs` (default
  `target_persona_id`; `challenge` and `rally` add an integer `target`,
  which the persona menu sends as a persona id) and, on a face not worn,
  refuses with that one line and no other reason. It runs first in `run()`, the persona menu and the
  availability reads, and `_dispatch_scene_adaptive` asks it too because a round declaration skips
  `run()`. An action with its own line for somebody elsewhere (`challenge`, `rally`,
  `send_away`) overrides `Action.persona_not_worn_refusal` and answers with
  that line, so the two cannot be told apart. The scene's REST request, cast and boon-options endpoints (`world.scenes.action_views`)
  never reach `run()` either and ask it before they read the character behind a target. A new action that takes a persona id needs nothing; one that reads a persona id under
  another kwarg name adds that name to `persona_target_kwargs`. `issue_org_task` empties the set,
  because a task acts on a face's standing and its mark need not be present. The organisation
  invite, promote, demote and expel actions, `charm_asset`, `invite_to_voyage` and `dreamwalk`
  empty it because the shared line would differ from what they say of a person who is not there:
  each asks `face_reaches` itself and answers with its own absent-person reply. An action may empty it
  only if nothing the actor gets back (a message, a refusal, a row it lets them read) ties the face
  aimed at to the character behind it. `mint_accusation`, `smear_accusation`, `start_frame_job` and
  `coerce` empty it too, because they act on the persona named (owner ruling 2026-12-07: "It needs
  to target the *persona*"): the secret they mint records that face (`Secret.subject_persona`) and
  every reader names it, the frame job compares faces, and leverage is over the face its secret is
  about (`has_leverage`, `world.scenes.services.same_face_for`). See `docs/systems/secrets.md`. A resolved character (telnet resolves a
  typed name first, see `world.scenes.name_search`) is never checked here. Not covered: kwargs that
  name a role other than "who the action is aimed at" (`persona_id` for the actor's own face,
  `sender_persona_id`, `holder_persona_id`, `mentor_persona_id`, `tenant_persona_id`,
  `npc_persona_id`, `invited_by_persona_id`, `on_behalf_of_persona_id`), a missive's `recipient_persona_id` (a letter is addressed to a
  face, `world.messengers`) and `give`'s `recipient_persona_id`, which checks the worn face itself and
  answers with its own neutral line.

## Prerequisites

`get_prerequisites()` is **load-bearing** — `run()` calls `check_availability()`
against all returned prerequisites after enhancements are applied and before
`execute()` is ever reached. A non-empty list is a hard gate, not advisory.

### Two built-in gates run BEFORE `get_prerequisites()`

`check_availability()` (`base.py`) consults two central, built-in gates ahead of
any action-specific `Prerequisite` — neither is opted into per-action; every
action gets both automatically:

1. **The dead gate (#2287)** — `Action._dead_gate_reason(actor)`. A dead actor
   is refused on every action key except `DEAD_ALLOWED_ACTION_KEYS`
   (`actions/constants.py` — the ghost-interlude spectator/off-ramp whitelist:
   `look`, `emit`, `pose`, `wake`, `retire`, `death_kudos`, …).
2. **The offscreen-act gate (#3412, ADR-0246)** — `Action._offscreen_gate_reason(actor)`,
   consulted only when the dead gate above did NOT already refuse. Delegates to
   `actions.offscreen_gate.offscreen_act_state(sheet, action_key)`: for the
   narrow set of "2.5 acts" in `OFFSCREEN_ACT_KEYS` (journal entries, character
   goals, persona swaps, proclamations), a character in a degraded lifecycle
   state (CAPTURED, unconscious, DEAD, RETIRED, UNKNOWN) gets ROUTED (refusal
   naming a rescue channel) or BLOCKED instead of ALLOWED. Every other action
   key resolves ALLOWED without a lifecycle read at all — see ADR-0246 for why
   this extends the dead gate's choke point rather than building a second one.

Both gates append to the same `failures` list `check_availability()` builds
before `get_prerequisites()` ever runs, so a refusal from either reads as an
ordinary unmet-prerequisite failure to every caller (web dispatch and telnet
alike) — no separate error path to special-case.

### kwargs-via-context convention

`check_availability()` receives `context={"kwargs": context.kwargs, "scene_data": sdm}`.
Prerequisites that need to inspect action-specific kwargs (e.g., the `item` kwarg
on `UseItemAction`) read them from `context["kwargs"]`:

```python
item_obj = (context or {}).get("kwargs", {}).get("item")
```

This lets a prerequisite see a second target or any other kwarg without being
coupled to the action's kwarg names by the base class.

`BuildWarrantPrerequisite` (#3477, in `prerequisites.py`; the rest of the prerequisite catalogue is in `REFERENCE.md`):

Resolution reads ONLY declared kwargs (dispatch passes raw client kwargs through `execute(**kwargs)`, which ignores extras — an undeclared `area_id` must never be what the warrant checks), all present targets must pass (two-place actions like `staff_move_room` check source AND destination), and a present-but-unresolvable target refuses.

## Persona menu and Story NPC rules

`build_persona_menu` (#4030, `persona_menu.py`; `GET /api/actions/characters/<id>/personas/<persona_id>/menu/`):

Consent is the one cause that removes an item without a reason, because a reason would state the target's private setting (ADR-5412-A); an item unavailable for any other reason still shows its reason.

- **One check, two callers.** Any inline check an `execute()` used to run before this feature
  moves into a `Prerequisite` the day that action joins the menu (see `ChallengeTargetPrerequisite`
  and `GuardAllyPrerequisite` above). This is the load-bearing rule behind ADR-4030: a menu is
  composed from prerequisites, never a parallel gate that can drift from `run()`.

- **`target_resolution.py`**: `resolve_persona_pk_to_character(persona_id)`, the one
  persona-to-character hop, since every web surface names a persona (which may be a mask) while
  registry actions act on the character underneath. Shared by Look (`target_persona_id`),
  Study, Challenge (`target`) and the scene guard actions (`target_persona_id`); each caller
  still runs its own perception/consent/presence checks afterward, so resolving never grants
  anything by itself.

- **NPC-ness is the character's.** An action that needs "is this a PC" calls
  `world.roster.services.activity.is_player_character` / `is_story_npc`, never `db_account`
  presence or "someone is playing it". `Character.active_account` is the borrower while an NPC is
  lent, so owner checks use `RosterEntry.created_by_account`.

## Adding a New Action

1. Create a new class in the appropriate `definitions/` file (or create a new file)
2. Subclass `Action`, set `key`, `name`, `icon`, `category`, `target_type`
3. Override `execute(actor, context, **kwargs)` with the action's logic
4. Override `get_prerequisites()` if the action has prerequisites — these are enforced
   by `run()` before `execute()` is called; read extra kwargs via `context["kwargs"]`
5. Add the action instance to `_ALL_ACTIONS` in `registry.py` — **also add its
   key to `expected_keys` in `actions/tests/test_base.py`**
   (`ActionRegistryTests.test_all_expected_actions_registered` is an exact-match
   assertion; a new Action without the corresponding key addition fails it).
   This test lives in CI's backend-shard-3, not necessarily the shard your
   edited app runs in — running only your new test module passes locally, so
   run the whole `actions` suite (`arx test actions --sqlite`) after adding an
   Action or telnet command, not just your new module.

6. Write its journey (#3657): a test in `integration_tests/` that types the telnet line through the handler or sends the web dispatch (`JourneyCase.telnet` / `.web`) and asserts what the player was told and what the rows hold. A unit test in `tests/` is for a shape no journey can reach (a prerequisite's branch, an effect handler's internals), never a second copy of the player path: the ledger `docs/testing/ledger/actions.csv` records which `tests/` modules were folded into the journeys and removed and a new `tests/test_<verb>.py` that only calls `.run()` down the happy path is the shape that gets removed next. Never patch the room's `msg_contents` to keep a test quiet: `secure` raised on its room line, after setting the policy, behind exactly that patch.

7. (Optional) Create a telnet command in `commands/` that delegates to the action

**Concurrent-PR conflict on the registry:** when several "telnet journey" PRs
land around the same time, they typically all append to the same insertion
point in `_ALL_ACTIONS` and `expected_keys` — a near-guaranteed 3-way conflict
on sync-with-main. Resolution is mechanical: keep **both** sides' appends
(concatenate the two Action lists / two key sets), never drop either — dropping
one breaks the exact-match test. Verify post-merge with `just test-fast
actions`; a failure there means a key was dropped or duplicated.

**Server-supplied kwargs never come from the client** (#3299). `SERVER_SUPPLIED_KWARGS`
(`actions/player_interface.py`, today `{"account"}`) names the kwargs only server code may set;
`dispatch_player_action` drops them from the client's kwargs before routing, which covers the
websocket `execute_action` inputfunc and REST `DispatchActionView` alike. An account-authorized
action (`actor=None`, `account=...`) gets its account from its own view (`request.user`) or
command (`self.account`) calling `.run()` directly, never through dispatch; through dispatch it
sees no account and refuses, or falls back to the actor's own account (`gm_standoff`, worship's
`gm_being_answer`). Before this, events, ceremonies, dramatic moments, GM standoff and worship
actions took whatever `account` a client sent. A new action that trusts a kwarg the server must
supply (an account, a staff flag, a resolved owner) adds the key to `SERVER_SUPPLIED_KWARGS`
and accepts only the model instance (`isinstance`), never a bare id; the
`server-supplied-kwarg-reviewer` agent checks for this.

**The web names a character by the face shown (#5403, ADR-5403-F).** A character's object id is
also their sheet id, so one sent to or taken from a browser joins a mask to its roster page.
Never put a character's id in a payload without `sheet_id_for_request` or the persona id. A
web dispatch of an action that declares no inputs passes `target_resolution.web_action_kwargs`
first; telnet does not. An action that declares inputs skips it, and its shapes do that work in
`bind_inputs`. A new action that declares no inputs and takes a character declares how:

- `objectdb_target_kwargs`: someone in front of the actor. `<name>_persona_id` arrives as the
  character under `<name>`, and an object id the actor may not use, or for someone they cannot
  perceive, is refused with `CANNOT_SEE_THEM_MESSAGE`. `persona_ids_it_reads` names a
  `_persona_id` kwarg the action resolves itself.
- `unplaced_character_kwargs`: sheet number(s) of someone the action needs here but reads for
  itself (`train_language`'s teacher, a GM's check targets). A number the actor may not use is
  replaced by one nobody has, so the action answers its own "not found". A number that names
  somebody from anywhere (a death honoured, materials granted, a planted lie) is taken as it is:
  "not found" there would say the person is near under another face.
- `gm_gated_targets`: a GM tool whose GM gate runs before it reads a target.
- `Action.web_refusal(actor, kwargs)`: a web-only refusal for a number the generic rules cannot
  see (a wound, a cast's target).

An `ActionRef` aimed at a character under another face carries `target_persona_id`
(`named_by_face` writes it, dispatch resolves it). `look_at_item` and the use menu take a persona
id for another character's body. `web_ids_of(actor, obj)` gives the `(object_id, persona_id)`
pair for a payload that lists things and characters together. A fight's object targets
(`volatile_object_target`, `redirect_object_target`) are read by combat declarations as well as
registry actions, so `player_interface._fight_object_kwargs` checks them for every dispatch.

**`objectdb_target_kwargs` does NOT auto-resolve on the REST dispatch path** (#2163,
a real bug that shipped past all per-task tests because they mocked the dispatch
hook). `objectdb_target_kwargs: ClassVar[frozenset[str]]` (declared on e.g.
`TraverseExitAction`, `items.py`'s several actions) is consumed **only** by the
websocket `execute_action` inputfunc's `_resolve_registry_kwargs`
(`server/conf/inputfuncs.py`) — and even there, only for kwargs whose wire key ends
in `_id` (`key.endswith("_id") and key[:-3] in objectdb_targets`), so the kwarg must
be named `<field>_id` (e.g. `target_id`), not the bare field name. The REST dispatch
path (`dispatch_player_action` → `_dispatch_registry`,
`actions/player_interface.py`) does **no** resolution of a raw object id: after the
checks above it passes the id straight to `action_obj.run()`. If your action takes an ObjectDB-typed
kwarg and is dispatched from the web via `useDispatchPlayerAction`/`postDispatchAction`
(REST, not the websocket), **resolve the id yourself inside `execute()`** — see
`_resolve_room()` in `definitions/locations.py:92-100` for the established pattern
(`ObjectDB.objects.filter(pk=kwargs.get("foo")).first()` when the value is an int,
falling through unchanged when it's already an ObjectDB, so the same `execute()`
works for both a telnet `.run()` call passing a resolved object and a REST dispatch
passing a raw id). Declaring `objectdb_target_kwargs` resolves no raw id on that path (it only
checks the id and resolves `<name>_persona_id`, see above), so don't rely on it, and
write at least one test that calls `.run()` with a plain int in that kwarg (not a
mock, not a pre-resolved object) to prove the REST shape actually works.

## Enhancement System

### Adding a New Effect Type

1. Create a new concrete model in `effect_configs.py` inheriting from `BaseEffectConfig`
2. Import it in `models.py` for Django model discovery
3. Create a handler function in `effects/<name>.py`
4. Register the handler in `effects/registry.py` `_HANDLER_REGISTRY`
5. Add the related name to `_CONFIG_RELATED_NAMES`
6. Write tests in `tests/test_effects.py`
7. Run `arx manage makemigrations actions`

`ActionEnhancement` source models implement one method, `should_apply_enhancement(actor, enhancement) -> bool` (involuntary filtering):

Sources only answer "does this actor have me right now?" The *effect* of the enhancement lives on the config model rows attached to the `ActionEnhancement`, not on the source.

### Enhancement Flow in `run()`

1. Build `ActionContext` with SceneDataManager
2. Apply voluntary enhancements via `enh.apply(context)` → dispatches to handlers
3. Query and apply involuntary enhancements via `enh.apply(context)`
4. **Emit `EventName.ACTION_INTENT`** (#3418; skipped when `actor is None`) — fires
   BEFORE the prerequisite gate, since intent means "the actor wants to do this,"
   not "the actor can." A trigger that cancels the flow (`stack.was_cancelled()`)
   short-circuits `run()` with a failure `ActionResult` right here, using the
   flow's `cancel_message` or a generic fallback — no prerequisite check, no AP
   charge, no `execute()`. A `MODIFY_PAYLOAD` step on the `target` field writes
   `context.kwargs["target"]` straight from the step's JSON `value` — correct
   only for a pk-shaped kwarg the action itself resolves (the
   `objectdb_target_kwargs` REST-dispatch shape, see above). Redirecting
   `target` to a real `ObjectDB` instance (so a real `execute()` body can call
   `target.location` etc.) goes through the resolving service function
   instead — `redirect_action_target`
   (`flows/service_functions/actions.py`), the action-layer counterpart of
   the movement-redirect pattern's `redirect_move` (ADR-0242/0243).
5. **Enforce prerequisites** — `check_availability()` is called against the
   post-enhancement (and post-redirect) kwargs; if any prerequisite is unmet, `run()`
   returns a failure `ActionResult` immediately (never reaches `execute()`). This is
   a hard gate, not advisory. See "Prerequisites" below for the kwargs-via-context
   convention.
6. Charge declarative AP + fatigue costs (`_charge_costs`) — fails if AP cannot be
   afforded.
7. Call `execute()` with context and kwargs
8. Run post-effects
9. **Emit `EventName.ACTION_RESULT`** (`_emit_result`, #3418; skipped when `actor is
   None`) — fires for every concluded attempt that reached this point, success or
   failure alike (a prerequisite-gate or AP-cost failure still emits; only the
   intent-cancel path in step 4 returns before any result event). `message` is
   coerced to `""` so authored comparison filters (e.g. `contains`) never receive
   `None`. Gathered at the actor's location **after** `execute()` and post-effects
   run — a successful `traverse` fires `ACTION_RESULT` in the destination room,
   not the room the actor departed from.

Generic per-action event declarations (`intent_event`/`result_event` fields on
`Action`) were removed in #3418 — every `Action` now goes through this same
`ACTION_INTENT`/`ACTION_RESULT` pair; author triggers filtered on `action_key`
(see `flows/events/payloads.py`'s `ActionIntentPayload`/`ActionResultPayload`)
instead of a per-action event name.

## Social Template Actions Return an Honest `ActionResult`

A web dispatch of one drops the `PendingActionResolution` from the reply
(`result_extraction.extract_dispatch_message_data`; it is not JSON), and a `target_persona_id`
that reaches nobody here is refused by `_SocialTemplateAction.web_refusal` (#5403).

`_SocialTemplateAction.execute()` (and subclasses like `EntranceAction`, in
`definitions/social.py`) return a plain `ActionResult` (success/message/data)
built by `_result_from_resolution`, **not** the richer `PendingActionResolution`
some code expects. The resolution object is stashed at
`result.data["resolution"]` — code that does
`result.main_result.check_result.success_level` after e.g. `PersuadeAction().run(...)`
raises `AttributeError: 'ActionResult' object has no attribute 'main_result'`.
Unwrap first: `resolution = result.data["resolution"]`, then
`resolution.main_result...`. (`main_result is None` means a paused resolution
that hasn't rolled its main step yet, which the success rule treats as not
having succeeded.)

**Side-effect wiring:** the shared `_resolve_template` helper (which already
runs `dispatch_effects`) is the right place for any post-resolution side effect
that should apply to *every* social template action
(Persuade/Intimidate/Deceive/Flirt/Perform/Entrance/RestoreSense). Wiring a
side effect into one `execute()` override only covers that one action — the
base `execute()` bypasses it.

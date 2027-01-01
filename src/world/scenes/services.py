from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import Q

from world.scenes.constants import SceneAction
from world.scenes.interaction_services import (
    get_active_scene,
    invalidate_active_scene_cache,
)
from world.scenes.models import Persona, Scene
from world.scenes.participation import keeps_a_log

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from typeclasses.characters import Character
    from world.character_sheets.models import CharacterSheet, Profile
    from world.forms.models import CharacterForm
    from world.scenes.models import PersonaDiscovery

ActionType = SceneAction


class MissingPrimaryPersonaError(LookupError):
    """A played Character is missing a CharacterSheet or PRIMARY persona.

    Per ``character_sheets/CLAUDE.md`` every played character has a
    CharacterSheet with a PRIMARY persona — that's a load-bearing repo
    invariant. Hitting this exception means something upstream broke that
    invariant (character_creation didn't finalize, test scaffolding skipped
    sheet setup, etc.) and we fail loud rather than silently bypass gates
    that depend on the persona.

    Lives here (not on ``npc_services``) because the resolver is general —
    NPCStanding, item-ownership audit snapshots, and mission flavor all
    want a PC's primary persona, and none of those callers should depend
    on the npc_services app.
    """

    def __init__(self, character: Character) -> None:
        super().__init__(
            f"Character {character!r} has no PRIMARY persona — required invariant "
            "(see character_sheets/CLAUDE.md). Check character_creation finalize "
            "or test setup."
        )
        self.character = character


def persona_for_character(character: Character) -> Persona:
    """Return the PC's PRIMARY persona; raise loud on missing sheet/persona.

    A played character without a sheet or PRIMARY persona is a programmer
    error per ``character_sheets/CLAUDE.md``; we surface that loudly rather
    than silently bypassing any gate that needs the persona (cooldown,
    standing, item ownership, etc.).
    """
    sheet = character.character_sheet
    if sheet is None:
        raise MissingPrimaryPersonaError(character)
    try:
        return sheet.primary_persona
    except ObjectDoesNotExist as exc:
        raise MissingPrimaryPersonaError(character) from exc


class ActivePersonaError(ValueError):
    """A ``set_active_persona`` call targeting a persona that isn't this sheet's.

    Carries a fixed ``user_message`` (per ``feedback_codeql_exceptions``) so the
    switch endpoint can surface a safe string without leaking object ids.
    """

    user_message = "That isn't one of this character's identities."


def active_persona_for_sheet(sheet: CharacterSheet) -> Persona:
    """The face a character is currently presenting as (#981).

    Returns the durable ``active_persona`` when set, else the PRIMARY persona.
    This is THE answer to "which persona is this character on right now" — gate
    every IC-meaningful read on this, never on ``primary_persona`` directly, so
    presenting as an ESTABLISHED alt or a TEMPORARY mask is honoured and a
    player's other faces never leak. Pure; never mutates. (Propagates the loud
    ``Persona.DoesNotExist`` only when the PRIMARY invariant is itself broken —
    the request-level resolver is the fail-closed boundary that maps that to a
    safe deny.)
    """
    active = sheet.active_persona
    if active is not None:
        return active
    return sheet.primary_persona


def is_scene_gm_or_staff(account: AccountDB | None, scene: Scene | None) -> bool:
    """Whether ``account`` is staff or the GM of ``scene`` (#5327).

    The one answer to "may this account act with a GM's authority in this scene" for what a
    GM's word pays out: choosing the resonance a dramatic-moment tag pays, undoing a reward and
    answering a waiting pick. ``Scene.is_gm`` decides and a scene owner never counts: every
    player present when a scene starts is one of its owners. A missing scene is staff-only.
    """
    if account is None or not account.is_authenticated:
        return False
    if account.is_staff:
        return True
    return scene is not None and scene.is_gm(account)


def sheet_is_in_scene(sheet: CharacterSheet, scene: Scene) -> bool:
    """Whether ``sheet`` is part of ``scene``: she posed in it, or her player joined it."""
    from world.roster.services.npc_lending import current_player_of  # noqa: PLC0415
    from world.scenes.models import Interaction, SceneParticipation  # noqa: PLC0415

    if Interaction.objects.filter(scene=scene, persona__character_sheet=sheet).exists():
        return True
    player = current_player_of(sheet)
    return (
        player is not None
        and SceneParticipation.objects.filter(scene=scene, account=player).exists()
    )


def persona_names_for_sheets(sheet_ids: Iterable[int]) -> dict[int, str]:
    """Batched ``active_persona_for_sheet`` name lookup, ONE round trip (two queries).

    The same answer as ``active_persona_for_sheet`` (the durable ``active_persona``
    when set, else PRIMARY) — but for many ``CharacterSheet`` ids at once, with no
    per-sheet query, for a caller building a label list over several participants
    (e.g. a room-wide outcome line). Sheets with neither an active nor a PRIMARY
    persona (a broken invariant, or a nonexistent id) are simply absent from the
    returned map rather than raising.
    """
    return {sheet_id: persona.name for sheet_id, persona in personas_for_sheets(sheet_ids).items()}


#: The name ``CharacterSheet`` keeps a character's own face under, once read.
PRIMARY_FACE = "primary_persona"


def worn_faces(sheet_ids: Iterable[int]) -> dict[int, Persona]:
    """``active_persona_for_sheet`` for many sheets, by sheet id, from memory (#5642).

    A sheet's face is kept on the sheet, so asking again costs no query; the sheets and faces
    not in memory yet are read together. Use ``personas_for_sheets`` for a caller that also
    shows each face's thumbnail. A sheet with neither an active nor a PRIMARY persona is
    absent from the map.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    sheets = {pk: CharacterSheet.get_cached_instance(pk) for pk in sheet_ids if pk is not None}
    unread = [pk for pk, sheet in sheets.items() if sheet is None]
    if unread:
        sheets.update(CharacterSheet.objects.in_bulk(unread))
    known = [sheet for sheet in sheets.values() if sheet is not None]
    faceless = [
        sheet
        for sheet in known
        if sheet.active_persona_id is None and PRIMARY_FACE not in sheet.__dict__
    ]
    if faceless:
        found = personas_for_sheets(sheet.pk for sheet in faceless)
        for sheet in faceless:
            if sheet.pk in found:
                sheet.__dict__[PRIMARY_FACE] = found[sheet.pk]
    return {
        sheet.pk: active_persona_for_sheet(sheet)
        for sheet in known
        if sheet.active_persona_id is not None or PRIMARY_FACE in sheet.__dict__
    }


def personas_for_sheets(sheet_ids: Iterable[int]) -> dict[int, Persona]:
    """Batched ``active_persona_for_sheet``: the face each sheet presents, two queries.

    The persona rows behind ``persona_names_for_sheets``, with their thumbnail joined,
    for a caller that shows a portrait as well as a name (the combat roster, #4802).
    A sheet with neither an active nor a PRIMARY persona is absent from the map.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.scenes.constants import PersonaType  # noqa: PLC0415

    ids = [pk for pk in sheet_ids if pk is not None]
    if not ids:
        return {}

    active_persona_id_by_sheet: dict[int, int] = dict(
        CharacterSheet.objects.filter(pk__in=ids, active_persona_id__isnull=False).values_list(
            "pk", "active_persona_id"
        )
    )
    primary_needed = {pk for pk in ids if pk not in active_persona_id_by_sheet}

    personas = Persona.objects.filter(
        Q(pk__in=active_persona_id_by_sheet.values())
        | Q(character_sheet_id__in=primary_needed, persona_type=PersonaType.PRIMARY)
    ).select_related("thumbnail")
    by_persona_id = {p.pk: p for p in personas}
    found: dict[int, Persona] = {
        p.character_sheet_id: p
        for p in by_persona_id.values()
        if p.character_sheet_id in primary_needed
    }
    for sheet_id, persona_id in active_persona_id_by_sheet.items():
        persona = by_persona_id.get(persona_id)
        if persona is not None:
            found[sheet_id] = persona
    return found


def set_active_persona(sheet: CharacterSheet, persona: Persona) -> None:
    """Set the character's active face (#981) — the ONLY mutator.

    Both doors that may change the face go through here: an explicit player
    switch, and an IC-forced swap (e.g. the TEMPORARY-mask system restoring the
    covered face via ``set_active_persona(sheet, covered_face)``). Validates the
    persona is one of *this* character's own faces — a foreign persona raises
    ``ActivePersonaError`` and never silently crosses identities.

    The room is sent its list again, built for each viewer, so the others read the new
    face without reloading. It is sent after the change commits (#5403).
    """
    from world.items.polish_services import (  # noqa: PLC0415
        recompute_persona_prestige_from_items,
    )
    from world.scenes.follow_services import carry_following_to_face  # noqa: PLC0415
    from world.scenes.name_search import worn_persona_of_sheet  # noqa: PLC0415
    from world.scenes.place_services import (  # noqa: PLC0415
        broadcast_room_state_after_commit,
        carry_seat_to_face,
    )

    if persona.character_sheet_id != sheet.pk:
        raise ActivePersonaError
    face_before = worn_persona_of_sheet(sheet)
    carry_following_to_face(sheet.character, persona)
    sheet.active_persona = persona
    sheet.save(update_fields=["active_persona"])
    carry_seat_to_face(sheet, persona)
    # What the body wears gives its prestige to the face shown, and no longer to the last (#6160).
    if face_before is not None and face_before != persona:
        recompute_persona_prestige_from_items(face_before)
    recompute_persona_prestige_from_items(persona)
    broadcast_room_state_after_commit(persona)


class PersonaCreationError(ValueError):
    """An invalid persona-creation request (#1127).

    Carries a fixed ``user_message`` (per ``feedback_codeql_exceptions``) so the creation
    endpoint surfaces a safe string. The specific reason is set per-raise.
    """

    user_message = "That identity can't be created."

    def __init__(self, message: str, *, user_message: str | None = None) -> None:
        super().__init__(message)
        if user_message is not None:
            self.user_message = user_message


def create_persona(
    sheet: CharacterSheet,
    *,
    name: str,
    persona_type: str,
    is_fake_name: bool = False,
    bypass_cap: bool = False,
) -> Persona:
    """Create a new ESTABLISHED or TEMPORARY persona for a character (#1127).

    The designed, validated creation path that replaces the removed raw ``ModelViewSet`` create
    (an identity-security-critical surface). Rules:

    - **PRIMARY is never created here** — it's minted once at character creation.
    - **System personas are never created here** (OOC narrator/GM identities).
    - **ESTABLISHED is capped** per sheet (``settings.MAX_ESTABLISHED_PERSONAS_PER_SHEET``); staff
      pass ``bypass_cap=True``. TEMPORARY masks are uncapped (throwaway).

    Enforces the **descriptor-never-auto-attach privacy invariant** (#1109) *structurally*: this
    creates the persona and **nothing else** — no ``PersonaTraitDescriptor`` is copied from a
    sibling face, so a new persona always starts with a blank descriptor set. Deliberate reuse is a
    later explicit author action, never a creation-time default.
    """
    from django.conf import settings  # noqa: PLC0415

    from world.scenes.constants import PersonaType  # noqa: PLC0415

    cleaned_name = (name or "").strip()
    if not cleaned_name:
        msg = "Persona name is required."
        raise PersonaCreationError(msg, user_message="A name is required.")

    if persona_type not in (PersonaType.ESTABLISHED, PersonaType.TEMPORARY):
        msg = f"persona_type {persona_type!r} cannot be created via the player flow."
        user_msg = "You can only create established identities or temporary masks."
        raise PersonaCreationError(msg, user_message=user_msg)

    if persona_type == PersonaType.ESTABLISHED and not bypass_cap:
        cap = settings.MAX_ESTABLISHED_PERSONAS_PER_SHEET
        existing = Persona.objects.filter(
            character_sheet=sheet, persona_type=PersonaType.ESTABLISHED
        ).count()
        if existing >= cap:
            msg = f"established-persona cap reached ({existing}/{cap})"
            user_msg = f"You already hold the most established identities allowed ({cap})."
            raise PersonaCreationError(msg, user_message=user_msg)

    if Persona.objects.filter(character_sheet=sheet, name=cleaned_name).exists():
        msg = f"persona name already used on this sheet: {cleaned_name!r}"
        user_msg = f"You already have a persona named {cleaned_name}. Choose another name."
        raise PersonaCreationError(msg, user_message=user_msg)

    return Persona.objects.create(
        character_sheet=sheet,
        name=cleaned_name,
        persona_type=persona_type,
        is_fake_name=is_fake_name,
    )


def create_mask(
    sheet: CharacterSheet,
    *,
    name: str,
    disguise_form: CharacterForm | None = None,
    disguise_kind: str | None = None,
) -> Persona:
    """Create a TEMPORARY anonymous **mask** — the "put on a mask" path (#1127).

    A throwaway, identity-obscuring (``is_fake_name=True``) TEMPORARY persona. When a
    ``disguise_form`` is supplied it is applied as a fake overlay over the wearer's real form
    (#1110), tying the social mask to the physical disguise; the wearer's active face is switched
    to the mask. Without a disguise form it is a name-only mask (sdesc-rendered until discovered).
    """
    from world.forms.models import DisguiseKind  # noqa: PLC0415

    mask = create_persona(
        sheet,
        name=name,
        persona_type="temporary",
        is_fake_name=True,
    )
    if disguise_form is not None:
        from world.forms.services import apply_disguise  # noqa: PLC0415

        kind = DisguiseKind(disguise_kind) if disguise_kind else DisguiseKind.MUNDANE
        apply_disguise(sheet.character, disguise_form, kind=kind)
    set_active_persona(sheet, mask)
    return mask


class GuiseProfileError(ValueError):
    """An invalid Guise-Sheet authoring request (#1270).

    Carries a fixed ``user_message`` (per ``feedback_codeql_exceptions``) so the authoring surface
    surfaces a safe string. Raised when authoring a guise for the PRIMARY face (whose real bio is
    the sheet's ``true_profile``, edited through the sheet — never as a guise).
    """

    user_message = "You can't give your true face a cover bio. Edit your real sheet instead."


def set_persona_profile(
    persona: Persona,
    *,
    concept: str | None = None,
    quote: str | None = None,
    background: str | None = None,
    edited_by: AccountDB | None = None,
) -> Profile:
    """Author the fabricated bio a non-primary persona presents — its **Guise Sheet** (#1270).

    A cover/established persona needs its OWN concept/quote/background so the *absence*
    of a bio doesn't instantly out it as fake. This is the **sole mutator** of ``Persona.profile``:
    it attaches a fresh ``Profile`` the first time the persona is given a bio, then updates only the
    fields passed (``None`` leaves a field untouched, so callers can edit one field at a time).

    PRIMARY is rejected — the real face's bio is the sheet's ``true_profile``, edited through the
    sheet, never authored here. Only narrative text is set; **lineage stays display-only** (the
    sheet's forwarding properties keep every *mechanical* lineage read on the real ``true_profile``,
    so a fabricated guise can never leak into mechanics).

    Each changed field goes through ``update_profile_text`` (#4229), so a guise's prose
    keeps the same version history as the true profile; ``edited_by`` names the staff
    account for a staff edit. An unchanged field writes no version.
    """
    from world.scenes.constants import PersonaType  # noqa: PLC0415

    if persona.persona_type == PersonaType.PRIMARY:
        msg = "Cannot author a guise profile for a PRIMARY persona."
        raise GuiseProfileError(msg)

    with transaction.atomic():
        return _write_guise(
            persona,
            edited_by,
            {
                "concept": concept,
                "quote": quote,
                "background": background,
            },
        )


def _write_guise(
    persona: Persona, edited_by: AccountDB | None, updates: dict[str, str | None]
) -> Profile:
    """``set_persona_profile``'s writes: the guise profile if missing, then each change."""
    from world.character_sheets.models import Profile  # noqa: PLC0415
    from world.character_sheets.services import update_profile_text  # noqa: PLC0415

    profile = persona.profile
    if profile is None:
        profile = Profile.objects.create()
        persona.profile = profile
        persona.save(update_fields=["profile"])
    for field_name, value in updates.items():
        if value is not None and value != getattr(profile, field_name):
            update_profile_text(profile, field_name, value, edited_by=edited_by)
    return profile


def broadcast_scene_message(scene: Scene, action: ActionType) -> None:
    """Send scene information to the characters in the scene's room, and to its watchers.

    Each character in the room is told, on the pages that play them; an NPC that somebody is
    playing is one of them. The player's other characters are not told, because their pages
    show the room they are in (#5774). A GM or a staff member who watches from elsewhere is
    told as well (``_watching_sessions``).

    The room caches its active scene when a scene starts or ends so that
    subsequent room state payloads can avoid extra database lookups.

    Args:
        scene: Scene to announce.
        action: Event type for the scene.
    """
    location = scene.room
    if location is None:
        return
    if action == SceneAction.UPDATE and scene.is_finished:
        return  # An edit of a scene that is over must not put pages back into it (#5774).
    if action in (SceneAction.START, SceneAction.END):
        invalidate_active_scene_cache(location)
        cast(Any, location).active_scene = scene if action == SceneAction.START else None
    players_here: dict[int, AccountDB] = {}
    for obj in location.contents:
        try:
            account = obj.account
        except AttributeError:
            continue
        # Nobody to tell: an exit, a prop, or a story NPC standing in the room unplayed (#4418).
        if account is None:
            continue
        players_here[account.pk] = account
        obj.msg(scene=((), _scene_payload(scene, action, account)))
    for account, sessions in _watching_sessions(scene, location, players_here):
        account.msg(scene=((), _scene_payload(scene, action, account)), session=sessions)


def _scene_payload(scene: Scene, action: ActionType, account: AccountDB) -> dict[str, Any]:
    """What a page is told of ``scene``, for the player ``account``."""
    from world.gm.prompt_services import account_can_gm_scene  # noqa: PLC0415

    return {
        "action": action,
        "scene": {
            "id": scene.id,
            "name": scene.name,
            "description": scene.description,
            "privacy_mode": scene.privacy_mode,
            "viewer_can_gm": account_can_gm_scene(account, scene),
            "viewer_has_log": keeps_a_log(scene) and scene.is_viewable_by(account),
        },
    }


def _watching_sessions(
    scene: Scene,
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - the room whose contents and scene are read
    players_here: dict[int, AccountDB],
) -> Iterator[tuple[AccountDB, list[Any]]]:
    """The pages from which a GM or staff member follows ``scene`` without being in its room.

    They belong to an account that takes part in the scene or plays somebody in the room, and
    that runs the scene (``is_scene_gm_or_staff``). Of its pages, one that plays nobody or a GM
    or staff character counts. One that plays somebody else shows that character's own room,
    and so does a GM character standing where another scene is running (#5774).
    """
    accounts = {part.account_id: part.account for part in scene.participations_cached}
    for account in {**accounts, **players_here}.values():
        if not is_scene_gm_or_staff(account, scene):
            continue
        sessions = [
            session
            for session in account.sessions.all()
            if _follows_from_afar(session.puppet, room)
        ]
        if sessions:
            yield account, sessions


def _follows_from_afar(
    puppet: ObjectDB | None,  # noqa: OBJECTDB_PARAM - whatever the session plays, if anything
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - the scene's room
) -> bool:
    """Whether a page that plays ``puppet`` may show the scene in ``room`` from elsewhere."""
    if puppet is None:
        return True
    if not puppet.is_story_runner or puppet.location == room:
        return False
    return get_active_scene(puppet.location) is None


def _normalized_persona_pair(
    persona: Persona | None, linked: Persona | None
) -> tuple[Persona, Persona] | None:
    """Normalize a persona pair to ``(lower pk, higher pk)``, matching ``PersonaDiscovery``'s own
    ``persona_discovery_normalized_order`` check constraint. ``None`` when the pair is degenerate
    — either side missing, or they're literally the same persona (nothing to link)."""
    if persona is None or linked is None or persona.pk == linked.pk:
        return None
    return (persona, linked) if persona.pk < linked.pk else (linked, persona)


def persona_discovery_between(
    persona: Persona | None, linked: Persona | None, discovered_by: CharacterSheet
) -> PersonaDiscovery | None:
    """The existing ``PersonaDiscovery`` row for this (unordered) persona pair + discoverer, if
    any — a pure read, never writes. ``None`` for a degenerate pair (see
    ``_normalized_persona_pair``) or when no such row exists yet."""
    from world.scenes.models import PersonaDiscovery  # noqa: PLC0415

    pair = _normalized_persona_pair(persona, linked)
    if pair is None:
        return None
    lower, higher = pair
    return PersonaDiscovery.objects.filter(
        persona=lower, linked_to=higher, discovered_by=discovered_by
    ).first()


def same_face_for(viewer_sheet: CharacterSheet | None, persona: Persona, other: Persona) -> bool:
    """Whether ``viewer_sheet`` may treat ``persona`` and ``other`` as one face (#5403).

    True when they are the same persona, or the viewer holds a ``PersonaDiscovery`` linking
    them. Two faces of one character are otherwise different people to everyone else, so a
    refusal, a success or a message never differs because they share a character. The one rule
    the worn-face gate (``persona_answers_for``), leverage and the frame job's culprit check share.
    """
    return other.pk in faces_known_as(viewer_sheet, persona)


def faces_known_as(viewer_sheet: CharacterSheet | None, persona: Persona) -> set[int]:
    """``persona``'s id and the id of every face the viewer has linked to it (#5403).

    ``same_face_for`` as a set, for a query that filters by face. Read from the viewer's
    cached discoveries, so asking again costs nothing.
    """
    known = {persona.pk}
    if viewer_sheet is None:
        return known
    for row in viewer_sheet.cached_persona_discoveries:
        if row.persona_id == persona.pk:
            known.add(row.linked_to_id)
        elif row.linked_to_id == persona.pk:
            known.add(row.persona_id)
    return known


def record_persona_discovery(
    persona: Persona | None, linked: Persona | None, discovered_by: CharacterSheet
) -> PersonaDiscovery | None:
    """Record that ``discovered_by`` learned ``persona`` and ``linked`` are the same person.

    The single writer of ``PersonaDiscovery`` rows — shared by ``world.clues.services``'s
    GM-authored clue-piercing path (``_grant_persona_link_target``, #2120) and
    ``world.forms.services.identification.attempt_identification``'s rolled-check path (#1107
    slice 5), so the normalization logic isn't duplicated between them. Idempotent
    (``get_or_create``) — attempting the same pair again is a no-op, not a duplicate row. Returns
    ``None`` without writing for a degenerate pair (see ``_normalized_persona_pair``) — e.g. the
    presented persona already IS the true persona, so there's nothing to pierce.
    """
    from world.scenes.models import PersonaDiscovery  # noqa: PLC0415

    pair = _normalized_persona_pair(persona, linked)
    if pair is None:
        return None
    lower, higher = pair
    discovery, _ = PersonaDiscovery.objects.get_or_create(
        persona=lower, linked_to=higher, discovered_by=discovered_by
    )
    return discovery

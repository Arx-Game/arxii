"""Death-permission gate for the acute-peril dying state (#1479, Task 3).

Determines whether a lethal outcome is structurally permitted for a given
victim/source pair. Damage can kill whatever dealt it (#5664), an attacker or
none. These rules apply before any risk math:

- PC source (ADR-0023): PvP is structurally non-lethal — death never permitted.
- Active death_deferred condition: a deferred-death condition blocks the outcome.
- Story protection: a story-critical victim is protected.
- No attacker (or the victim themselves): a player's character whose player is not
  connected cannot die of it.

Task 7 (#1479) adds the involved-party narrowing helpers used by scene-round
resolution: ``hostile_drove_round`` (did the encounter that downed the victim act
this round?), ``potential_rescuer_present`` (could anyone present stabilize them?),
and the ``mark_abandoned`` / ``clear_abandoned`` markers that stamp/clear
``ConditionInstance.abandoned_since_round``.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from actions.models.consequence_pools import ConsequencePool
    from world.character_sheets.models import CharacterSheet
    from world.conditions.models import ConditionInstance
    from world.scenes.models import SceneRound


def acute_peril_condition_ids() -> list[int]:
    """Primary keys of the conditions subject to the #1479 involved-party HOLD / abandonment.

    This is the HOLD/ABANDONMENT classification — "whose peril depends on who is
    menacing them and whether anyone will rescue them." That is BLEED_OUT only.

    PLUMMETING is deliberately EXCLUDED: a fall is environmental and
    self-completing — gravity does not care who is watching, so a plummeting
    character is never "held" waiting for a hostile/rescuer and is never resolved
    through an abandonment consequence pool. Their fall always advances to impact
    (per-round descent while a round ticks, or immediate resolution when no round
    drives it — see ``world.areas.positioning.plummet``).

    Note this NO LONGER mirrors ``round_services._danger_persists``, which still
    keys a DANGER round on BLEED_OUT *and* PLUMMETING so the round keeps ticking
    the descent until impact clears the Plummeting condition. The two sets diverge
    on purpose: ``_danger_persists`` = "keep the round alive"; this = "hold/abandon
    a downed victim."

    Found through ``VitalsConsequenceConfig.bleed_out_condition`` (#4739), never by
    name; an unset designation drops out, so the list is empty and nothing holds.
    """
    from world.vitals.peril_designations import bleed_out_condition_id  # noqa: PLC0415

    return [pk for pk in (bleed_out_condition_id(),) if pk is not None]


def acute_peril_instances(victim_sheet: "CharacterSheet") -> "QuerySet[ConditionInstance]":
    """Return the victim's active hold/abandonment-eligible ConditionInstances (Bleeding Out).

    Plummeting is excluded by ``acute_peril_condition_ids``; see its docstring.
    """
    from world.conditions.models import ConditionInstance  # noqa: PLC0415

    return ConditionInstance.objects.filter(
        target_id=victim_sheet.character_id,
        condition_id__in=acute_peril_condition_ids(),
        resolved_at__isnull=True,
    )


def _acute_peril_source_ids(victim_sheet: "CharacterSheet") -> set[int]:
    """ObjectDB ids of the characters who inflicted the victim's acute peril."""
    return {
        inst.source_character_id
        for inst in acute_peril_instances(victim_sheet)
        if inst.source_character_id is not None
    }


def hostile_drove_round(
    victim_sheet: "CharacterSheet",
    scene_round: "SceneRound",
    declared_ids: set[int],
) -> bool:
    """Return True when a hostile party drove THIS round against a downed victim.

    A downed victim's acute peril (e.g. Bleeding Out) advances on the END tick only
    while "the encounter that downed them is still acting." That is true when the
    character who inflicted the peril (``ConditionInstance.source_character``) is a
    participant of this round who declared this round — i.e. their participant pk is
    in ``declared_ids`` (the snapshot taken before declarations are resolved/deleted).

    ``declared_ids`` is the set of SceneRoundParticipant pks with a deferred
    declaration this round (``round_services.resolve_scene_round`` builds it).
    """
    source_ids = _acute_peril_source_ids(victim_sheet)
    if not source_ids:
        return False

    from world.scenes.models import SceneRoundParticipant  # noqa: PLC0415

    source_participant_ids = set(
        SceneRoundParticipant.objects.filter(
            scene_round=scene_round,
            character_sheet__character_id__in=source_ids,
        ).values_list("pk", flat=True)
    )
    return bool(source_participant_ids & declared_ids)


def potential_rescuer_present(
    victim_sheet: "CharacterSheet",
    room: "ObjectDB",  # noqa: OBJECTDB_PARAM
    *,
    exclude_character_id: int | None = None,
) -> bool:
    """Return True when someone present could plausibly stabilize the downed victim.

    A potential rescuer is any character in ``room`` who is conscious (``can_act``),
    is NOT the victim, and is NOT the hostile source of the victim's peril (an
    ally/neutral bystander). The abandonment marker is only stamped when such a
    rescuer exists — if nobody could help, "abandoned" is not the right framing.

    ``exclude_character_id`` omits one further character from the rescuer set —
    used by the solo-departure path (``Room.at_object_leave`` fires while the
    mover is still in ``room.contents``, so the departing character must not be
    counted as a remaining rescuer). Thin wrapper over the shared
    ``conscious_bystander_present`` core (#1813); the hostile-source exclusion is
    resolved here (not moved into the shared helper) since it is specific to acute
    peril's involved-party classification.
    """
    from world.vitals.services import conscious_bystander_present  # noqa: PLC0415

    source_ids = _acute_peril_source_ids(victim_sheet)
    exclude_ids = frozenset(
        source_ids | ({exclude_character_id} if exclude_character_id is not None else set())
    )
    return conscious_bystander_present(
        room, subject_id=victim_sheet.character_id, exclude_ids=exclude_ids
    )


def mark_abandoned(victim_sheet: "CharacterSheet", scene_round: "SceneRound") -> None:
    """Stamp ``abandoned_since_round`` on the victim's acute-peril instances (once).

    Only stamps when a potential rescuer is present (see ``potential_rescuer_present``)
    and never overwrites an existing stamp — the marker records the FIRST round the
    victim was left to hold, not the latest.
    """
    room = victim_sheet.character.location
    if room is None or not potential_rescuer_present(victim_sheet, room):
        return
    for inst in acute_peril_instances(victim_sheet).filter(abandoned_since_round__isnull=True):
        inst.abandoned_since_round = scene_round.round_number
        inst.save(update_fields=["abandoned_since_round"])


def clear_abandoned(victim_sheet: "CharacterSheet") -> None:
    """Clear ``abandoned_since_round`` — a hostile party is driving the round again."""
    for inst in acute_peril_instances(victim_sheet).filter(abandoned_since_round__isnull=False):
        inst.abandoned_since_round = None
        inst.save(update_fields=["abandoned_since_round"])


def is_pc_source(source_character: "ObjectDB | None") -> bool:  # noqa: OBJECTDB_PARAM
    """Return True when source_character is a player character.

    Uses the canonical, offline-safe PC-detection convention: an active
    ``RosterTenure`` (``world.roster.services.activity.is_player_character``),
    NOT ``character.db_account`` (#4091 task 12 fix round 3 -- Evennia's
    ``unpuppet_object`` clears ``db_account`` the instant nobody is actively
    connected, so an offline PC source used to read as an NPC here and could
    kill, breaking ADR-0023's PvP-is-non-lethal rule). ``is_player_character``
    also counts a puppeted character (``db_account`` set), so nothing the old
    test called a PC stops being one, except a story NPC a GM or Guide plays,
    which stays an NPC and so can kill (#4418, ADR-4418). Returns False for a
    None source; a source with no CharacterSheet (e.g. an ephemeral combat
    mook) is a PC only while someone is puppeting it, the same answer the
    pre-#4091 test gave.
    """
    from world.roster.services.activity import is_player_character  # noqa: PLC0415

    if source_character is None:
        return False
    sheet = source_character.character_sheet
    if sheet is None:
        return source_character.db_account is not None
    return is_player_character(sheet)


def is_away_player(sheet: "CharacterSheet") -> bool:
    """True for a player's character whose player is not connected.

    Nobody dies because their player is away (#5664): harm with no attacker cannot kill
    such a character, and a fall stops at 1 health. A story NPC is never one, played or not.
    """
    from world.roster.services.activity import is_player_character  # noqa: PLC0415
    from world.roster.services.presence import session_count  # noqa: PLC0415

    return is_player_character(sheet) and session_count(sheet.character) == 0


def _attacker(
    victim_sheet: "CharacterSheet",
    source_character: "ObjectDB | None",  # noqa: OBJECTDB_PARAM
) -> "ObjectDB | None":
    """``source_character``, or None when it is the victim: harm they did to themselves."""
    if source_character is None or source_character.pk == victim_sheet.character_id:
        return None
    return source_character


def harmed_by_another_players_character(
    victim_sheet: "CharacterSheet",
    source_character: "ObjectDB | None",  # noqa: OBJECTDB_PARAM
) -> bool:
    """True when another player's character did this to a PvP-protected victim (ADR-0023).

    Such harm never kills, and takes none of the victim's anima (#5664).
    """
    from world.roster.services.activity import is_pvp_protected_victim  # noqa: PLC0415

    attacker = _attacker(victim_sheet, source_character)
    return is_pc_source(attacker) and is_pvp_protected_victim(victim_sheet)


def death_is_permitted(
    *,
    victim_sheet: "CharacterSheet",
    source_character: "ObjectDB | None" = None,  # noqa: OBJECTDB_PARAM
) -> bool:
    """Return True only when death is a structurally valid outcome.

    Harm with no attacker can kill (#5664); a source that is the victim counts as none
    (their own trap or dose, a collapse from exhaustion). Returns False when ANY of:

    - There is no attacker and the victim is a player's character whose player is not
      connected (``is_away_player``).
    - The attacker is a PC AND the victim is PvP-protected
      (``is_pvp_protected_victim``: ADR-0023, PvP is non-lethal). That covers a
      player character and, conservatively, any character with a roster entry
      that is not a story NPC (an unheld Available character, a GM/Staff OOC
      character). A PC source against a story NPC is permitted, whoever is
      playing it: NPC-ness follows the character (ADR-4418).
    - The victim carries an active death_deferred condition.
    - The victim is story-critical and the attacker is not a participant, or there is
      no attacker (#1874).
    - The victim is in a story its GM marked as non-lethal (#6146).
    """
    attacker = _attacker(victim_sheet, source_character)
    if attacker is None:
        if is_away_player(victim_sheet):
            return False
    elif harmed_by_another_players_character(victim_sheet, attacker):
        return False

    from world.conditions.services import has_death_deferred  # noqa: PLC0415

    if has_death_deferred(victim_sheet.character):
        return False

    from world.stories.services.lethality import story_forbids_death  # noqa: PLC0415

    return not story_forbids_death(victim_sheet, attacker)


def select_abandonment_pool(
    source_character: "ObjectDB | None",  # noqa: OBJECTDB_PARAM
    *,
    victim_sheet: "CharacterSheet",
) -> "ConsequencePool":
    """Return the abandonment ConsequencePool appropriate for the source type.

    Routes to one of three pre-authored pools by source character kind:
    - PC source and a PvP-protected victim → ``abandonment_pvp`` pool (ADR-0023: die
      row filtered at runtime). A PC abandoning a dying story NPC uses the enemy
      pool instead (ADR-4418), as ``death_is_permitted`` allows that death.
    - Non-PC (NPC) source → ``abandonment_enemy`` pool.
    - None source, or the victim themselves → ``abandonment_environmental`` pool.

    The pools must be seeded in the database (via
    ``world.vitals.factories.create_abandonment_pools``) before this
    function is called.  Raises ``ConsequencePool.DoesNotExist`` if the
    named pool is absent — treat that as a seeding gap, not a logic error.
    """
    from actions.models import ConsequencePool  # noqa: PLC0415
    from world.vitals.constants import (  # noqa: PLC0415
        POOL_ABANDONMENT_ENEMY,
        POOL_ABANDONMENT_ENVIRONMENTAL,
        POOL_ABANDONMENT_PVP,
    )

    attacker = _attacker(victim_sheet, source_character)
    if harmed_by_another_players_character(victim_sheet, attacker):
        pool_name = POOL_ABANDONMENT_PVP
    elif attacker is not None:
        pool_name = POOL_ABANDONMENT_ENEMY
    else:
        pool_name = POOL_ABANDONMENT_ENVIRONMENTAL

    return ConsequencePool.objects.get(name=pool_name)

"""Twisted-rite secret leak (#2289, spec Decision 2 + 10).

When a ceremony secretly serves the officiant's hidden god, perceptive
witnesses may sense the rite's forms are subtly wrong. Eligibility routes
through the existing consent register (the ``secret-investigation`` category,
antagonism tree) — mirroring ``accusation_permitted`` — then a hidden
Perception/Investigation ("Search") roll decides; success mints a RESEARCH clue
against the officiant's worship Secret: a hunch to investigate (#4331), not a
reveal. Failures are silent.
"""

import logging
from typing import TYPE_CHECKING

from world.ceremonies.models import Ceremony, get_ceremony_config
from world.checks.services import difficulty_points
from world.clues.constants import ClueResolution, ClueTargetKind
from world.clues.models import Clue

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.roster.models import RosterTenure

logger = logging.getLogger(__name__)

SECRET_INVESTIGATION_CATEGORY_KEY = "secret-investigation"  # noqa: S105 — consent slug


def _active_tenure(sheet: "CharacterSheet") -> "RosterTenure | None":
    from world.roster.models import RosterTenure  # noqa: PLC0415

    return RosterTenure.objects.filter(
        roster_entry__character_sheet=sheet, end_date__isnull=True
    ).first()


def _may_investigate(observer_sheet: "CharacterSheet", officiant_sheet: "CharacterSheet") -> bool:
    """Consent gate: may this observer investigate the officiant's secrets."""
    from world.consent.models import SocialConsentCategory  # noqa: PLC0415
    from world.consent.services import consent_blocks_targeting  # noqa: PLC0415

    owner_tenure = _active_tenure(officiant_sheet)
    if owner_tenure is None:
        return True  # tenure-less officiant (NPC) — no consent register to consult
    try:
        category = SocialConsentCategory.objects.get_by_natural_key(
            SECRET_INVESTIGATION_CATEGORY_KEY
        )
    except SocialConsentCategory.DoesNotExist:
        return True  # category not seeded (bare test DB) — no gate to apply
    return not consent_blocks_targeting(
        owner_tenure=owner_tenure,
        category=category,
        actor_tenure=_active_tenure(observer_sheet),
    )


def run_twisted_rite_leak(*, ceremony: Ceremony, officiant_sheet: "CharacterSheet") -> int:
    """Roll each eligible witness's Search check; mint clues on success.

    Returns the number of clues minted. No-ops when the officiant has no
    worship Secret (nothing to point at) or the rite is not twisted.
    """
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.checks.models import CheckType  # noqa: PLC0415
    from world.clues.constants import SEARCH_CHECK_TYPE_NAME  # noqa: PLC0415

    if not ceremony.is_twisted:
        return 0
    try:
        declaration = officiant_sheet.worship_declaration
    except ObjectDoesNotExist:
        return 0
    worship_secret = declaration.secret if declaration else None
    if worship_secret is None:
        return 0
    check_type = CheckType.objects.filter(name=SEARCH_CHECK_TYPE_NAME).first()
    if check_type is None:
        return 0

    from world.magic.constants import MagicActivity  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
    from world.scenes.level_services import scene_level  # noqa: PLC0415

    config = get_ceremony_config()
    room = ceremony.location.objectdb
    # The setting's number of levels above the level of the rite's scene (#5405). A ceremony
    # opened with no scene of its own takes the scene running in its room.
    scene = ceremony.scene or get_active_scene(room)
    difficulty = difficulty_points(scene_level(scene) + config.leak_detect_difficulty_level)
    # Every witness rolls with the same SENSING_MAGIC terms: read them once.
    sensing_terms = activity_skill_terms(MagicActivity.SENSING_MAGIC)
    minted = 0
    for obj in room.contents:
        try:
            observer_sheet = obj.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            continue
        if observer_sheet is None or observer_sheet.pk == officiant_sheet.pk:
            continue
        if _observer_senses_twist(
            observer=obj,
            observer_sheet=observer_sheet,
            officiant_sheet=officiant_sheet,
            check_type=check_type,
            difficulty=difficulty,
            worship_secret=worship_secret,
            sensing_terms=sensing_terms,
        ):
            minted += 1
    return minted


def _observer_senses_twist(  # noqa: PLR0913
    *,
    observer,
    observer_sheet,
    officiant_sheet,
    check_type,
    difficulty,
    worship_secret,
    sensing_terms,
) -> bool:
    """One witness: consent gate → hidden Search roll → clue mint on success.

    ``sensing_terms`` are the ``SENSING_MAGIC`` skill terms, read once for every witness.
    """
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.clues.services import find_clue  # noqa: PLC0415
    from world.roster.models import RosterEntry  # noqa: PLC0415

    if not _may_investigate(observer_sheet, officiant_sheet):
        return False
    result = perform_check_with_modifiers(
        observer,
        check_type,
        target_difficulty=difficulty,
        extra_traits=sensing_terms,
    )
    if result.outcome is None or result.outcome.success_level <= 0:
        return False
    entry = RosterEntry.objects.filter(character_sheet=observer_sheet).first()
    if entry is None:
        return False
    # A hunch that something is off, not proof (#4331): a RESEARCH lead the witness
    # can investigate, never an on-the-spot reveal of the secret. The mode is part of
    # the lookup, so a leak clue stored AUTOMATIC before this fix is left alone and a
    # RESEARCH one is used (or created) beside it.
    clue = Clue.objects.filter(
        target_kind=ClueTargetKind.SECRET,
        target_secret=worship_secret,
        resolution_mode=ClueResolution.RESEARCH,
    ).first()
    if clue is None:
        clue = Clue.objects.create(
            target_kind=ClueTargetKind.SECRET,
            target_secret=worship_secret,
            resolution_mode=ClueResolution.RESEARCH,
            name="Something off about the rite",
            description=(
                "PLACEHOLDER — the liturgy's forms bent subtly away from the "
                "god they were spoken for."
            ),
        )
    find_clue(entry, clue)
    return True

"""Services for the intake Ritual of the Durance (#2479).

The intake rite is the registration ceremony that enters a new Gifted into
the Durance arc. It is structurally similar to the level-advancement Durance
rite, but instead of advancing a class level it enrolls the character in an
intake cohort and sets their ``durance_entered_at`` marker.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.utils import timezone

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.magic.models.sessions import RitualSession
    from world.progression.models.durance_cohort import CohortEnrollment, DuranceCohort
    from world.scenes.models import Persona, Scene
    from world.societies.models import Organization


def get_or_create_open_academy_cohort(
    academy: Organization, scene: Scene | None = None
) -> DuranceCohort:
    """Return the current open intake cohort for the Academy, creating one if needed.

    A cohort is considered open while ``closed_at`` is NULL. There should be at most
    one open cohort per Academy; this function lazily creates it.
    """
    from world.progression.models.durance_cohort import DuranceCohort

    cohort = DuranceCohort.objects.filter(organization=academy, closed_at__isnull=True).first()
    if cohort is None:
        cohort = DuranceCohort.objects.create(organization=academy, enrollment_scene=scene)
    return cohort


def enroll_in_durance_cohort(
    *,
    persona: Persona,
    cohort: DuranceCohort,
    scene: Scene | None = None,
) -> CohortEnrollment:
    """Idempotently enroll a persona in a Durance cohort.

    Updates the cached ``CharacterSheet.durance_cohort`` FK for cheap reads.
    """
    from world.progression.models.durance_cohort import CohortEnrollment

    enrollment, _ = CohortEnrollment.objects.get_or_create(
        cohort=cohort,
        persona=persona,
        defaults={"enrollment_scene": scene},
    )
    sheet = persona.character_sheet
    if sheet.durance_cohort_id != cohort.pk:
        sheet.durance_cohort = cohort
        sheet.save(update_fields=["durance_cohort"])
    return enrollment


def _post_testament(
    inductee_sheet: CharacterSheet, *, testament: str
) -> tuple[Scene | None, object | None]:
    """Post the testament oration as a POSE via the active-scene helper.

    With no testament the pose is the name alone: the Glimpse story and the life
    beats are private, so only the player's own words may carry them.
    """
    from world.magic.audere_majora import _post_declaration

    text = (testament or "").strip()
    if not text:
        text = f"I am {inductee_sheet.character.key}."
    return _post_declaration(inductee_sheet.character, text, as_self=True)


def _record_witnesses(
    session: RitualSession,
    scene: Scene | None,
    inductee: CharacterSheet,
) -> list[Persona]:
    """Record scene witnesses for the registration rite."""
    from world.societies.knowledge_services import scene_witness_personas

    if scene is None:
        return []
    excluded = {inductee.pk, session.initiator_id}
    return [p for p in scene_witness_personas(scene) if p.character_sheet_id not in excluded]


def register_durance_via_session(*, session: RitualSession) -> dict:
    """Fire handler for the intake Ritual of the Durance.

    Dispatched by ``fire_session`` inside the session's transaction. For each
    ACCEPTED inductee (participant who is not the initiator):
    - Post the player's testament as a POSE to the room.
    - Enroll the active persona in the current open Academy cohort.
    - Set ``CharacterSheet.durance_entered_at``.
    - Record witnesses from the scene.

    Refuses the whole rite, naming the one, when somebody is not in the officiant's room or
    an inductee is registered already (``durance_entered_at`` set). Refuses it too when there
    is no Academy to register with.

    Returns a dict with ``enrolled`` and ``witnessed`` lists.
    """
    from world.magic.constants import ParticipantState
    from world.magic.exceptions import RitualSessionError
    from world.progression.services.advancement import refuse_apart

    refuse_apart(session)

    result = {"enrolled": [], "witnessed": []}

    accepted = session.participants.filter(state=ParticipantState.ACCEPTED)
    inductees = [p for p in accepted if p.character_sheet_id != session.initiator_id]
    if not inductees:
        return result

    for participant in inductees:
        if participant.character_sheet.durance_entered_at is not None:
            # Named by the face on the invitation, never the one under it (#5403).
            msg = f"{participant.name_shown()} is already registered for the Durance."
            raise RitualSessionError(msg)

    academy = _get_shroudwatch_academy()
    if academy is None:
        msg = "Registration is closed because there is no Academy."
        raise RitualSessionError(msg)

    cohort = get_or_create_open_academy_cohort(academy, scene=session.scene)

    for participant in inductees:
        inductee = participant.character_sheet
        persona = inductee.primary_persona
        testament = participant.participant_kwargs.get("testament", "").strip()
        scene, _interaction = _post_testament(inductee, testament=testament)

        enroll_in_durance_cohort(persona=persona, cohort=cohort, scene=scene)

        inductee.durance_entered_at = timezone.now()
        inductee.save(update_fields=["durance_entered_at"])

        witnesses = _record_witnesses(session, scene, inductee)
        result["witnessed"].extend(witnesses)

        result["enrolled"].append(persona)

    return result


def _get_shroudwatch_academy() -> Organization | None:
    """Resolve the Shroudwatch Academy organization, if seeded."""
    from world.societies.models import Organization

    return Organization.objects.filter(name="Shroudwatch Academy").first()

"""Ceremony lifecycle services (#2289).

The single write paths for ceremonies. Actions call these; commands and web
converge on the actions. Spec Decisions 10–13 (issue #2289) are implemented
here: being/presented mapping (10), belief-aligned devotion (11), bounded
abandonment (12), retired honorees (13).
"""

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING

from django.db import IntegrityError, transaction
from django.utils import timezone

from world.ceremonies.constants import (
    CeremonyStatus,
    CeremonyTypeKey,
    ConversionOfferStatus,
    SeanceOfferStatus,
)
from world.ceremonies.models import (
    Ceremony,
    CeremonyHonoree,
    CeremonyOffering,
    CeremonySpeech,
    CeremonyType,
    OfferingSignal,
    get_ceremony_config,
)
from world.items.constants import MeaningSignalKind
from world.roster.selectors import played_by
from world.scenes.persona_display import identity_revealed_to_viewer

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from world.ceremonies.models import (
        SeanceManifestationOffer,
        WeddingConsentOffer,
        WorshipConversionOffer,
    )
    from world.character_sheets.models import CharacterSheet
    from world.items.models import ItemInstance
    from world.items.types import ItemMeaning
    from world.magic.models import Facet
    from world.scenes.models import Persona
    from world.societies.models import PhilosophicalArchetype
    from world.traits.models import CheckOutcome
    from world.worship.models import (
        PledgeDetails,
        RequestedItem,
        WorshipGrant,
        WorshippedBeing,
        WorshipRite,
    )
    from world.worship.types import DevotionBump, SacrificedItem, SacrificeOutcome

logger = logging.getLogger(__name__)

#: The longest line a giver may add to a sacrifice (#4530).
PLAYER_LINE_MAX_LENGTH = 200
CEREMONY_CHECK_TYPE_NAME = "Ceremony Rites"
SPEECH_CHECK_TYPE_NAME = "Performance"
SPEECH_SPECIALIZATION_NAME = "Oratory"
CEREMONY_LEGEND_SOURCE = "Ceremony"
# PLACEHOLDER content mapping (#2361): reuses the existing Apostate-authored
# scandal vocabulary (#1464) for old→new conversion framing rather than
# minting new PhilosophicalArchetype rows — see ``_conversion_archetypes``.
_CONVERSION_BETRAYAL_ARCHETYPE = "Treacherous Scandal"
_ERR_NOT_YOUR_CHARACTER = "That isn't your character to answer for."
_ERR_OFFER_ALREADY_ANSWERED = "That offer has already been answered."


class CeremonyError(Exception):
    """Player-facing ceremony failure; ``user_message`` is safe to display."""

    def __init__(self, msg: str, *, user_message: str | None = None) -> None:
        super().__init__(msg)
        self.user_message = user_message or msg


class SeanceOfferError(Exception):
    """Player-facing consent/offer failure; ``user_message`` is safe to display.

    Originally the Seance manifestation-offer error (#2393); reused as-is by
    ``respond_to_wedding_consent_offer`` (#2358) — same account-authorized shape.
    """

    def __init__(self, msg: str, *, user_message: str | None = None) -> None:
        super().__init__(msg)
        self.user_message = user_message or msg


class ConversionOfferError(Exception):
    """Player-facing conversion-offer failure; ``user_message`` is safe to display."""

    def __init__(self, msg: str, *, user_message: str | None = None) -> None:
        super().__init__(msg)
        self.user_message = user_message or msg


def _officiant_declaration(officiant_sheet: "CharacterSheet"):
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        return officiant_sheet.worship_declaration
    except ObjectDoesNotExist:
        return None


def _resolve_beings(
    officiant_sheet: "CharacterSheet", explicit: "WorshippedBeing | None"
) -> tuple["WorshippedBeing", "WorshippedBeing"]:
    """Decision 10: map the optional explicit being to (being, presented_being)."""
    declaration = _officiant_declaration(officiant_sheet)
    public = declaration.public_being if declaration else None
    secret = declaration.secret_being if declaration else None

    if explicit is None:
        if public is None:
            msg = "You must name the being this rite is for — you have no public worship."
            raise CeremonyError(msg)
        return public, public
    if secret is not None and explicit.pk == secret.pk and public is not None:
        # The twisted rite: secretly serves the hidden god behind the public front.
        return secret, public
    return explicit, explicit


def _validate_honorees_for_type(
    ceremony_type: CeremonyType,
    faces: "list[Persona]",
    *,
    officiant_sheet: "CharacterSheet",
    title=None,
    is_staff_fiat: bool = False,
) -> None:
    """Decision 13/#2361/#2358 pre-open validation, per ceremony type."""
    if ceremony_type.key in (CeremonyTypeKey.FUNERAL, CeremonyTypeKey.SEANCE):
        from world.vitals.services import is_dead  # noqa: PLC0415

        if not faces:
            msg = "A funeral needs at least one deceased to honor."
            if ceremony_type.key == CeremonyTypeKey.SEANCE:
                msg = "A seance needs at least one dead soul to call."
            raise CeremonyError(msg)
        from world.scenes.constants import PersonaType  # noqa: PLC0415

        for face in faces:
            # A face that is not the character's own never died (#5403): the answer is the
            # one a living person of that name gets, whatever became of whoever wears it,
            # so no rite for it opens, runs a will or calls the dead.
            if face.persona_type != PersonaType.PRIMARY or not is_dead(face.character_sheet):
                # The face's name (#5403): ``str(sheet)`` reads "Sheet for Hobb" (#3657).
                msg = f"{face.name} still lives; the rite of passing is not theirs."
                raise CeremonyError(msg)
    if ceremony_type.key == CeremonyTypeKey.CONVERSION and len(faces) != 1:
        msg = "A conversion rite has exactly one convert."
        raise CeremonyError(msg)
    if ceremony_type.key == CeremonyTypeKey.CORONATION:
        _validate_coronation_open(
            faces, title, officiant_sheet=officiant_sheet, is_staff_fiat=is_staff_fiat
        )


def _validate_rite_for_type(ceremony_type: CeremonyType, worship_rite, true_being) -> None:
    """A RITE ceremony carries exactly one tier 3 rite of the TRUE being (#3777).

    Tier 1 and 2 rites are solo scene acts (``perform_worship_rite``); only a
    tier 3 rite is held as a ceremony. The rite belongs to the being the
    officiant actually serves, not the presented one, so a twisted rite still
    performs the true being's liturgy (Decision 10). Every other ceremony type
    carries no rite.
    """
    from world.worship.constants import RiteTier  # noqa: PLC0415

    if ceremony_type.key != CeremonyTypeKey.RITE:
        if worship_rite is not None:
            msg = "Only a rite ceremony performs a worship rite."
            raise CeremonyError(msg)
        return
    if worship_rite is None:
        msg = "Name the rite this ceremony performs."
        raise CeremonyError(msg)
    if not worship_rite.is_active or worship_rite.being_id != true_being.pk:
        msg = "That rite is not one of this being's."
        raise CeremonyError(msg)
    if worship_rite.kind.tier != RiteTier.PERILOUS:
        msg = "That rite is a scene act, not a ceremony; perform it where you stand."
        raise CeremonyError(msg)


def _validate_coronation_open(
    faces: "list[Persona]",
    title,
    *,
    officiant_sheet: "CharacterSheet",
    is_staff_fiat: bool,
) -> None:
    """CORONATION precondition (#2358 overnight ruling): solemnize-only.

    Exactly one honoree, who must already hold ``title`` (granted elsewhere via
    the house/realm systems — no title-passing mechanics live here), unless the
    caller is staff/GM fiat (mirrors ``pass_title``'s own "succession applied,
    or staff fiat" comment). A caller outside the holder check without fiat is
    the contested-claim case — rejected here, pushed to GM-adjudicated play
    rather than an auto-formula. Also rejects a repeat coronation for a title
    this honoree already holds a completed ``Coronation`` record for — a
    DIFFERENT title (a later imperial coronation after a ducal one) still
    works, since uniqueness is per (honoree, title).

    The title is the character's, so a face the officiant does not know to be that
    character does not hold it (#5403): answering otherwise would say who wears it.
    """
    from world.ceremonies.models import Coronation  # noqa: PLC0415
    from world.roster.models import Kinsperson  # noqa: PLC0415

    if title is None:
        msg = "A coronation must name the title being solemnized."
        raise CeremonyError(msg)
    expected_honorees = 1
    if len(faces) != expected_honorees:
        msg = "A coronation honors exactly one sovereign."
        raise CeremonyError(msg)
    honoree_sheet = faces[0].character_sheet
    honoree_name = faces[0].name
    known = identity_revealed_to_viewer(faces[0], viewer_sheet=officiant_sheet)
    if not known and not is_staff_fiat:
        msg = f"{honoree_name} does not hold {title} — there is nothing to solemnize."
        raise CeremonyError(msg)
    if Coronation.objects.filter(honoree_sheet=honoree_sheet, title=title).exists():
        msg = f"{honoree_name} has already been crowned for {title}."
        raise CeremonyError(msg)
    if is_staff_fiat:
        return
    holder_kin = Kinsperson.objects.filter(sheet=honoree_sheet).first()
    if holder_kin is None or title.holder_id != holder_kin.pk:
        msg = f"{honoree_name} does not hold {title} — there is nothing to solemnize."
        raise CeremonyError(msg)


def open_ceremony(  # noqa: PLR0913
    *,
    officiant_persona: "Persona",
    type_key: str,
    honoree_sheets: "list[CharacterSheet]" = (),
    honoree_faces: "list[Persona] | None" = None,
    location_profile,
    being: "WorshippedBeing | None" = None,
    scene=None,
    event=None,
    title=None,
    is_staff_fiat: bool = False,
    worship_rite: "WorshipRite | None" = None,
) -> Ceremony:
    """Open a ceremony at a location, recognizing zero or more honorees.

    ``honoree_faces`` names the face of each honoree (#5403). Without it each of
    ``honoree_sheets`` is named by their primary face.

    Funerals and Seances require every honoree dead (retired stays valid, Decision 13).
    A Conversion requires exactly one honoree — the convert (#2361). CORONATION requires
    the single honoree already hold ``title`` (or staff fiat). Only one OPEN ceremony
    may exist per location (DB constraint).
    """
    ceremony_type = CeremonyType.objects.filter(key=type_key).first()
    if ceremony_type is None:
        msg = "That kind of ceremony is not recognized."
        raise CeremonyError(msg)
    if honoree_faces is None:
        honoree_faces = [sheet.primary_persona for sheet in honoree_sheets]
    honoree_sheets = [face.character_sheet for face in honoree_faces]
    _validate_honorees_for_type(
        ceremony_type,
        honoree_faces,
        officiant_sheet=officiant_persona.character_sheet,
        title=title,
        is_staff_fiat=is_staff_fiat,
    )

    officiant_sheet = officiant_persona.character_sheet
    _refuse_closed_honorees(ceremony_type, officiant_sheet, honoree_faces, scene)
    true_being, presented = _resolve_beings(officiant_sheet, being)
    _validate_rite_for_type(ceremony_type, worship_rite, true_being)

    try:
        with transaction.atomic():
            ceremony = Ceremony.objects.create(
                ceremony_type=ceremony_type,
                officiant=officiant_persona,
                being=true_being,
                presented_being=presented,
                location=location_profile,
                scene=scene,
                event=event,
                title=title if ceremony_type.key == CeremonyTypeKey.CORONATION else None,
                worship_rite=worship_rite,
            )
            CeremonyHonoree.objects.bulk_create(
                CeremonyHonoree(
                    ceremony=ceremony,
                    honoree_sheet=face.character_sheet,
                    honoree_persona=face,
                    honoree_face_name=face.name,
                )
                for face in honoree_faces
            )
            _create_open_side_offers(ceremony, officiant_sheet)
    except IntegrityError as exc:
        msg = "A ceremony is already underway here."
        raise CeremonyError(msg) from exc

    if ceremony.is_twisted:
        from world.ceremonies.leak import run_twisted_rite_leak  # noqa: PLC0415

        run_twisted_rite_leak(ceremony=ceremony, officiant_sheet=officiant_sheet)
    return ceremony


_ASKS_ITS_HONOREES = (
    CeremonyTypeKey.SEANCE,
    CeremonyTypeKey.CONVERSION,
    CeremonyTypeKey.WEDDING,
)


def _refuse_closed_honorees(
    ceremony_type: "CeremonyType",
    officiant_sheet: "CharacterSheet",
    faces: "list[Persona]",
    scene: object,
) -> None:
    """A block or mute with anybody the rite would ask refuses it, before any row (#5846)."""
    from world.scenes.action_services import NOT_RECEPTIVE_REFUSAL  # noqa: PLC0415
    from world.scenes.block_services import closed_request_targets  # noqa: PLC0415

    if ceremony_type.key not in _ASKS_ITS_HONOREES:
        return
    closed = closed_request_targets(
        sender_sheet=officiant_sheet,
        target_sheets=[f.character_sheet for f in faces if f.character_sheet != officiant_sheet],
        flag=True,
        scene=scene,
    )
    if closed:
        face = next(f for f in faces if f.character_sheet == closed[0])
        raise CeremonyError(NOT_RECEPTIVE_REFUSAL.format(target=face.name))


def _shown_offers[OfferQS: QuerySet](offers: OfferQS) -> OfferQS:
    """The waiting offers their honoree is shown: none across a block or mute (#5846)."""
    from world.scenes.block_services import closed_waiting_ids  # noqa: PLC0415

    hidden = closed_waiting_ids(
        (
            offer.pk,
            offer.ceremony_honoree.ceremony.officiant,
            offer.ceremony_honoree.honoree_persona
            or offer.ceremony_honoree.honoree_sheet.primary_persona,
        )
        for offer in offers.select_related(
            "ceremony_honoree__ceremony__officiant",
            "ceremony_honoree__honoree_persona",
            "ceremony_honoree__honoree_sheet",
        )
    )
    return offers.exclude(pk__in=hidden)


def _once_per_character(honorees: "Iterable[CeremonyHonoree]") -> "list[CeremonyHonoree]":
    """One row for each character, however many of their faces the rite names (#5403)."""
    found: dict[int, CeremonyHonoree] = {}
    for honoree in honorees:
        found.setdefault(honoree.honoree_sheet_id, honoree)
    return list(found.values())


def _create_open_side_offers(ceremony: Ceremony, officiant_sheet: "CharacterSheet") -> None:
    """Type-specific pending-offer rows minted at OPEN — SEANCE, CONVERSION, WEDDING."""
    if ceremony.ceremony_type.key == CeremonyTypeKey.SEANCE:
        from world.ceremonies.models import SeanceManifestationOffer  # noqa: PLC0415

        SeanceManifestationOffer.objects.bulk_create(
            SeanceManifestationOffer(ceremony_honoree=honoree)
            for honoree in _once_per_character(ceremony.honorees.all())
        )
    if ceremony.ceremony_type.key == CeremonyTypeKey.CONVERSION:
        from world.ceremonies.models import WorshipConversionOffer  # noqa: PLC0415

        convert_honoree = ceremony.honorees.get()
        if convert_honoree.honoree_sheet_id != officiant_sheet.pk:
            # PC-officiated route (Ratified amendment #1a): the convert is
            # someone other than the officiant — needs a consent offer. A
            # self-officiated solo rite (Ratified amendment #1b) needs none:
            # nobody consents to their own choice.
            WorshipConversionOffer.objects.create(ceremony_honoree=convert_honoree)
    if ceremony.ceremony_type.key == CeremonyTypeKey.WEDDING:
        # Ratified 2026-08-15: the OFFICIANT's start action (this call) creates
        # the accept prompt for BOTH spouse honorees — consent lives at the
        # ceremony, not at propose_betrothal.
        from world.ceremonies.models import WeddingConsentOffer  # noqa: PLC0415

        WeddingConsentOffer.objects.bulk_create(
            WeddingConsentOffer(ceremony_honoree=honoree) for honoree in ceremony.honorees.all()
        )


@dataclass(frozen=True)
class ItemReading:
    """What an item means to the one giving it up, read before it is destroyed (#4500).

    ``percent`` is the favored-facet multiplier that applied (100 for none) and ``facet``
    the favored facet it carried, if any. ``request`` is the pledge or rite request it filled
    (#4530), whose points are in ``meaning`` as a ``REQUESTED`` signal. ``effective_points``
    is the meaning points times that multiplier: they ease a sacrifice check and set a
    ceremony offering's pool grant and devotion. Nothing here reads the item's price.
    """

    meaning: "ItemMeaning"
    percent: int
    facet: "Facet | None"
    request: "RequestedItem | None" = None

    @property
    def effective_points(self) -> int:
        return self.meaning.points * self.percent // 100


@dataclass(frozen=True)
class OfferedItem:
    """One item given up to a being (#4333 slice 2, #4500).

    ``value`` and ``legend_value`` are snapshots for the record; only ``legend_value`` is
    ever read (ceremony prestige). ``counted`` is True when the item had meaning points and
    a place in the week's limit.
    """

    name: str
    value: int
    legend_value: int
    reading: ItemReading
    counted: bool
    worship_grant: "WorshipGrant | None"


def read_item(
    instance: "ItemInstance",
    sheet: "CharacterSheet",
    *,
    facet: "Facet | None",
    being: "WorshippedBeing | None" = None,
    request: "RequestedItem | None" = None,
) -> ItemReading:
    """The item's meaning points for ``sheet``, with the favored-facet multiplier.

    ``being`` is the being it is given up to: the resonance fed signal reads the
    resonances that being lists (#4520). ``request`` is the pledge or rite request the item
    fills (#4530); its points join the item's signals as a ``REQUESTED`` one."""
    from world.items.services.meaning import item_meaning  # noqa: PLC0415
    from world.items.types import ItemMeaning  # noqa: PLC0415
    from world.worship.invocation_services import get_devotion_config  # noqa: PLC0415
    from world.worship.request_services import requested_signal  # noqa: PLC0415

    config = get_devotion_config()
    percent = get_ceremony_config().offering_favored_facet_multiplier_percent if facet else 100
    meaning = item_meaning(instance, sheet, config=config, being=being)
    if request is not None:
        meaning = ItemMeaning((*meaning.signals, requested_signal(request, config)))
    return ItemReading(meaning=meaning, percent=percent, facet=facet, request=request)


def give_up_item(  # noqa: PLR0913 - the item, the being and what it was read as are co-equal
    instance: "ItemInstance",
    being: "WorshippedBeing",
    *,
    reading: ItemReading,
    counted: bool,
    granted_by: "CharacterSheet",
    reason: str,
) -> OfferedItem:
    """Take an offered item out of play and, when it counts, feed ``being``'s pool.

    The shared step of a ceremony offering and a shrine sacrifice (#3777, #4333, #4500).
    The item is soft-destroyed, never deleted (owner ruling 2026-10-18, #4461): it keeps
    its design and the record that it was crafted, and an item that fed its wearer outfit
    resonance cannot be deleted without losing that history. ``preserve=True`` is passed
    explicitly because a given-up item keeps its design whatever ``differs_from_template``
    says; a bare throwaway is soft-deleted too and the purge removes it after its grace
    period. A counted item grants ``effective_points x offering_pool_per_point`` to the
    pool whatever the roll; an item with no meaning points, or past the week's limit,
    feeds nothing. Its price is never read.
    """
    from world.items.services.usage import destroy_consumed_item_instance  # noqa: PLC0415
    from world.worship.services import grant_worship  # noqa: PLC0415

    config = get_ceremony_config()
    value = instance.template.value
    legend_value = instance.legend_value
    name = str(instance)
    destroy_consumed_item_instance(instance, preserve=True, note=f"Given up to {being}: {reason}")
    grant = None
    credited = reading.effective_points * config.offering_pool_per_point if counted else 0
    if credited > 0:
        grant = grant_worship(being, credited, granted_by=granted_by, reason=reason)
    return OfferedItem(
        name=name,
        value=value,
        legend_value=legend_value,
        reading=reading,
        counted=counted,
        worship_grant=grant,
    )


def write_offering_signals(offering: CeremonyOffering, reading: ItemReading) -> None:
    """Snapshot the item's meaning signals onto its offering record (#4500)."""
    OfferingSignal.objects.bulk_create(
        OfferingSignal(
            offering=offering,
            kind=signal.kind,
            points=signal.points,
            detail=signal.detail,
            requested_item=(
                reading.request if signal.kind == MeaningSignalKind.REQUESTED else None
            ),
        )
        for signal in reading.meaning.signals
    )


def record_offering(
    *, ceremony: Ceremony, item_instances: "list[ItemInstance]"
) -> list[CeremonyOffering]:
    """Sacrifice items: destroy them, feed the being's pool, log offerings.

    Decision 11: the pool grant always goes to the TRUE being; the offerer's
    devotion follows the being they *believe* they served (presented when the
    rite is twisted — here the offerer is the officiant, who always knows the
    truth, so their devotion tracks the true being).

    #4500: an item counts by what it means to the officiant, never its price. Its meaning
    points (doubled for a favored facet) set the pool grant and the officiant's devotion
    (``devotion_per_offering_point``); an item with no points, or past the week's limit
    shared with shrine sacrifices, is given up for nothing. A ceremony offering is not
    rolled separately: the ceremony's own rite roll is its check. A natural weapon (#4898)
    is part of the body and is refused before anything is given up.
    """
    _require_open(ceremony)
    _refuse_natural_weapons(item_instances)
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415
    from world.worship.constants import PledgeCreditSource  # noqa: PLC0415
    from world.worship.sacrifice_services import sacrifice_slots_left  # noqa: PLC0415
    from world.worship.services import bump_devotion  # noqa: PLC0415
    from world.worship.types import FavorSource  # noqa: PLC0415

    config = get_ceremony_config()
    officiant_sheet = ceremony.officiant.character_sheet
    week = get_current_game_week()
    slots_left = sacrifice_slots_left(officiant_sheet, ceremony.being, game_week=week)
    facets = favored_facets_by_item(ceremony.being, item_instances)
    offerings: list[CeremonyOffering] = []
    for instance in item_instances:
        # #3777: an item carrying a facet the TRUE being favors pleases it more;
        # the multiplier scales its meaning points.
        reading = read_item(
            instance, officiant_sheet, facet=facets.get(instance.pk), being=ceremony.being
        )
        counted = reading.effective_points > 0 and slots_left > 0
        if counted:
            slots_left -= 1
        offered = give_up_item(
            instance,
            ceremony.being,
            reading=reading,
            counted=counted,
            granted_by=officiant_sheet,
            reason=f"ceremony:{ceremony.pk}",
        )
        offering = CeremonyOffering.objects.create(
            ceremony=ceremony,
            item_name=offered.name,
            item_value=offered.value,
            item_legend_value=offered.legend_value,
            worship_grant=offered.worship_grant,
            offered_by=ceremony.officiant,
            facet=reading.facet,
            game_week=week,
            counted=counted,
        )
        write_offering_signals(offering, reading)
        offerings.append(offering)
        if counted:
            bump_devotion(
                officiant_sheet,
                ceremony.being,
                reading.effective_points * config.devotion_per_offering_point,
                source=FavorSource(kind=PledgeCreditSource.CEREMONY_OFFERING, offering=offering),
            )
    return offerings


def favored_facets_by_item(
    being: "WorshippedBeing", item_instances: "list[ItemInstance]"
) -> "dict[int, Facet]":
    """Each of ``item_instances`` carrying a Facet ``being`` favors (BeingFacet),
    mapped to the first such facet by facet name.

    One query over the being's favored facets and one over the offered items'
    ItemFacet rows, before anything is deleted; empty when the being favors
    nothing, which skips the second query.
    """
    from world.items.models import ItemFacet  # noqa: PLC0415

    favored_facet_ids = set(being.being_facets.values_list("facet_id", flat=True))
    if not favored_facet_ids or not item_instances:
        return {}
    found: dict[int, Facet] = {}
    for row in (
        ItemFacet.attached()
        .filter(item_instance__in=item_instances, facet_id__in=favored_facet_ids)
        .select_related("facet")
        .order_by("facet__name", "pk")
    ):
        found.setdefault(row.item_instance_id, row.facet)
    return found


def record_speech(
    *,
    ceremony: Ceremony,
    speaker_persona: "Persona",
    target_honoree: CeremonyHonoree | None = None,
) -> CeremonySpeech:
    """Recognize a speaker; their Performance/Oratory roll shapes the tally."""
    _require_open(ceremony)
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.magic.constants import MagicActivity  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415
    from world.skills.models import Specialization  # noqa: PLC0415

    check_type = CheckType.objects.filter(name=SPEECH_CHECK_TYPE_NAME).first()
    success_level = None
    if check_type is not None:
        oratory = Specialization.objects.filter(
            name=SPEECH_SPECIALIZATION_NAME,
            parent_skill__name=SPEECH_CHECK_TYPE_NAME,
        ).first()
        result = perform_check_with_modifiers(
            speaker_persona.character_sheet.character,
            check_type,
            specialization=oratory,
            extra_traits=activity_skill_terms(MagicActivity.CEREMONY),
        )
        if result.outcome is not None:
            success_level = result.outcome.success_level
    return CeremonySpeech.objects.create(
        ceremony=ceremony,
        speaker=speaker_persona,
        success_level=success_level,
        target_honoree=target_honoree,
    )


def _require_wedding_consent(ceremony: Ceremony) -> None:
    """WEDDING may not finish until every honoree's consent offer is ACCEPTED.

    Ratified 2026-08-15: both spouses must accept the officiant's start-time
    prompt before the rite can complete. A DECLINE already aborts the whole
    ceremony via ``respond_to_wedding_consent_offer`` (ABANDONED — finish never
    reaches this ceremony again), so the only live case here is an outstanding
    PENDING offer — the officiant trying to rush the rite past an unanswered
    prompt.
    """
    from world.ceremonies.models import WeddingConsentOffer  # noqa: PLC0415

    outstanding = WeddingConsentOffer.objects.filter(ceremony_honoree__ceremony=ceremony).exclude(
        status=SeanceOfferStatus.ACCEPTED
    )
    if outstanding.exists():
        msg = "Not every spouse has consented — the rite cannot be completed."
        raise CeremonyError(msg)


@dataclass(frozen=True)
class CeremonyFinish:
    """What finishing a ceremony did: the ceremony, and the favor its officiant earned with the
    being (``DevotionBump``; None when their Rites result paid nothing), with any base favor that
    paid owed favor first (#4349)."""

    ceremony: Ceremony
    officiant_favor: "DevotionBump | None" = None


def finish_ceremony(*, ceremony: Ceremony, sincere: bool | None = None) -> CeremonyFinish:
    """Close the rite: quality roll, renown tallies, worship, funeral effects.

    ``sincere`` is the heart-vs-lip-service choice (#2361 Ratified amendment #2)
    for a SELF-officiated CONVERSION honoree only (the officiant IS the convert,
    so there is no WorshipConversionOffer to read it from). Ignored for every
    other ceremony type, and ignored for a PC-officiated CONVERSION — there the
    choice was already recorded on the offer at accept time
    (``respond_to_conversion_offer``). Defaults True (sincere) when unspecified.

    WEDDING may not finish until every honoree's consent offer is ACCEPTED
    (#2358) — see ``_require_wedding_consent``.
    """
    _require_open(ceremony)
    if ceremony.ceremony_type.key == CeremonyTypeKey.WEDDING:
        _require_wedding_consent(ceremony)
    honorees = _once_per_character(ceremony.honorees.select_related("honoree_sheet"))
    # What the rite binds comes first (#5710): a refusal must leave no roll, deed or favor
    # behind, because the rite stays open and can be finished again.
    _bind_honorees(ceremony, honorees)
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.magic.constants import MagicActivity  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415

    config = get_ceremony_config()
    officiant_sheet = ceremony.officiant.character_sheet

    quality_level = 0
    rites_outcome = None
    check_type = CheckType.objects.filter(name=CEREMONY_CHECK_TYPE_NAME).first()
    if check_type is not None:
        # The rite follows the TRUE being's forms (Decision 10) — its tradition
        # specialization applies even when the presentation claims another god.
        result = perform_check_with_modifiers(
            officiant_sheet.character,
            check_type,
            specialization=ceremony.being.tradition.rites_specialization,
            extra_traits=activity_skill_terms(MagicActivity.CEREMONY),
        )
        if result.outcome is not None:
            rites_outcome = result.outcome
            quality_level = result.outcome.success_level
    # #3777: a RITE ceremony's award row is resolved here, before a single honor
    # is written; finish is not atomic, so a content gap must surface first.
    rite_award = _resolve_rite_award(ceremony, rites_outcome)

    multiplier = max(
        25, 100 + quality_level * config.quality_multiplier_percent_per_level
    )  # percent; floor keeps a botched rite from zeroing the honors (PLACEHOLDER)

    offering_legend_total = sum(o.item_legend_value for o in ceremony.offerings.all())
    speeches = list(ceremony.speeches.all())
    honoree_base = config.base_honoree_prestige + offering_legend_total
    total_awarded = 0
    for honoree in honorees:
        amount = _award_honoree(
            honoree,
            ceremony=ceremony,
            speeches=speeches,
            base=honoree_base,
            multiplier=multiplier,
            speech_prestige_base=config.speech_prestige_base,
            sincere=sincere,
        )
        if amount is None:
            # CONVERSION honoree declined, or never answered — the rite
            # concludes but honors nothing for them (mirrors a declined
            # Seance offer): no deed, no worship repoint.
            continue
        total_awarded += amount

    if total_awarded > 0:
        officiant_cut = total_awarded * config.officiant_cut_percent // 100
        if officiant_cut > 0:
            _mint_ceremony_deed(
                officiant_sheet,
                f"Officiated a {ceremony.ceremony_type.name.lower()}",
                persona=ceremony.officiant,
            )
    officiant_bump = _pay_officiant_favor(officiant_sheet, ceremony.being, rites_outcome)
    _pay_rite_award(ceremony, officiant_sheet, rites_outcome, rite_award, check_type)

    if ceremony.ceremony_type.key == CeremonyTypeKey.FUNERAL:
        for honoree in honorees:
            execute_will(honoree.honoree_sheet)

    ceremony.quality_level = quality_level
    ceremony.status = CeremonyStatus.COMPLETED
    ceremony.finished_at = timezone.now()
    ceremony.save(update_fields=["quality_level", "status", "finished_at"])
    revoke_seance_manifestations(ceremony)
    return CeremonyFinish(ceremony=ceremony, officiant_favor=officiant_bump)


def _pay_officiant_favor(
    officiant_sheet: "CharacterSheet", being, rites_outcome
) -> "DevotionBump | None":
    """The officiant's favor with the ceremony's being, by their Rites result (#4349).

    The OFFICIANT ``FavorOutcomeAward`` row for ``rites_outcome`` is the base favor, scaled by
    the officiant's earning rate in ``bump_devotion``. With no Rites roll (the check type is not
    seeded) the Partial Success row is used; a missing row pays 0.
    """
    from world.worship.constants import FavorAwardKind, PledgeCreditSource  # noqa: PLC0415
    from world.worship.invocation_services import (  # noqa: PLC0415
        outcome_award,
        partial_success_outcome,
    )
    from world.worship.services import bump_devotion  # noqa: PLC0415
    from world.worship.types import FavorSource  # noqa: PLC0415

    outcome = rites_outcome if rites_outcome is not None else partial_success_outcome()
    amount = outcome_award(FavorAwardKind.OFFICIANT, outcome) or 0
    if amount <= 0:
        return None
    return bump_devotion(
        officiant_sheet,
        being,
        amount,
        source=FavorSource(kind=PledgeCreditSource.CEREMONY, outcome_tier=outcome),
    )


def _resolve_rite_award(ceremony: Ceremony, rites_outcome):
    """The (tier, outcome) award a RITE ceremony will pay, or None when there is
    nothing to pay (no rite, or no Rites check type seeded so no roll). A
    missing row is a ``CeremonyError`` raised before any honor is written."""
    if ceremony.worship_rite_id is None or rites_outcome is None:
        return None
    from world.worship.exceptions import WorshipRiteError  # noqa: PLC0415
    from world.worship.rite_services import award_for  # noqa: PLC0415

    try:
        return award_for(ceremony.worship_rite, rites_outcome)
    except WorshipRiteError as exc:
        raise CeremonyError(exc.user_message) from exc


def _pay_rite_award(
    ceremony: Ceremony, officiant_sheet, rites_outcome, rite_award, check_type
) -> None:
    """A RITE ceremony pays its tier 3 award off the officiant's Rites roll (#3777).

    The same ``apply_rite_award`` a solo rite uses, so the performance row, the
    resonance ledger source and the weekly favor cap are one path. Participants
    earn their own resonance through dramatic-moment tags, not here. ``rite_award``
    was resolved by ``_resolve_rite_award`` before the honors; None means nothing
    to pay. ``check_type`` is the officiant's Rites roll, whose stat the bonus resonance check
    borrows (#5308).
    """
    if rite_award is None:
        return
    from world.worship.rite_services import apply_rite_award  # noqa: PLC0415

    apply_rite_award(
        officiant_sheet,
        ceremony.worship_rite,
        rites_outcome,
        scene=ceremony.scene,
        ceremony=ceremony,
        award=rite_award,
        check_type=check_type,
    )


def _bind_honorees(ceremony: Ceremony, honorees: list[CeremonyHonoree]) -> None:
    """Record what the rite makes of its honorees: a marriage or a crowning.

    Either may be refused with a ``CeremonyError``. ``finish_ceremony`` calls this before
    it pays anything, so a refused rite pays nothing (#5710).
    """
    if ceremony.ceremony_type.key == CeremonyTypeKey.WEDDING:
        _solemnize_wedding_honorees(honorees)

    if ceremony.ceremony_type.key == CeremonyTypeKey.CORONATION and honorees:
        _record_coronation(ceremony, honorees[0])


def abandon_ceremony(*, ceremony: Ceremony) -> Ceremony:
    """Decision 12: close the rite awarding nothing; frees the location + ghost window."""
    _require_open(ceremony)
    ceremony.status = CeremonyStatus.ABANDONED
    ceremony.finished_at = timezone.now()
    ceremony.save(update_fields=["status", "finished_at"])
    revoke_seance_manifestations(ceremony)
    return ceremony


def revoke_seance_manifestations(ceremony: Ceremony) -> None:
    """Force-unpuppet any manifested RETIRED honoree when a Seance closes (#2393).

    Dead-but-unretired honorees keep their ordinary puppet access after the
    seance closes (only their emit/pose window narrows back down) — only a
    retired honoree's temporary puppet grant is torn down here, mirroring
    ``vitals.services.retire_character``'s own unpuppet-on-retire loop. No-op
    for any non-Seance ceremony type.
    """
    if ceremony.ceremony_type.key != CeremonyTypeKey.SEANCE:
        return
    from world.ceremonies.models import SeanceManifestationOffer  # noqa: PLC0415
    from world.vitals.services import is_retired  # noqa: PLC0415

    offers = SeanceManifestationOffer.objects.filter(
        ceremony_honoree__ceremony=ceremony, status=SeanceOfferStatus.ACCEPTED
    ).select_related("ceremony_honoree__honoree_sheet")
    for offer in offers:
        sheet = offer.ceremony_honoree.honoree_sheet
        if not is_retired(sheet):
            continue
        character = sheet.character
        account = character.db_account
        if account is None:
            continue
        for session in list(character.sessions.all()):
            try:
                account.unpuppet_object(session)
            except Exception:
                logger.exception("unpuppet on seance close failed for sheet %s", sheet.pk)


def _solemnize_wedding_honorees(honorees) -> None:
    """WEDDING rite: marry the honorees, with or without a betrothal (#4232).

    Every consenting wedding records the marriage. An active Betrothal between
    the honorees' kinsperson nodes lands everything it negotiated in one
    stroke (``solemnize_wedding``: union, marriage pact, tier prestige);
    without one the rite records the union and nothing else, so two
    commoners, or a noble and a commoner, marry as surely as two houses. An
    honoree with no node yet gets one first, so nobody is dropped at the
    altar for having been made before every sheet got a node (#2062). A
    refusal from either path (no law of marriage, a promise no longer
    standing) reaches the officiant as a ``CeremonyError``.
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.roster.services.kinship import (  # noqa: PLC0415
        KinshipServiceError,
        ensure_node_for_sheet,
        open_wedlock_union_among,
        record_marriage,
        record_union_faces,
    )
    from world.societies.houses.models import Betrothal  # noqa: PLC0415
    from world.societies.houses.pact_services import solemnize_wedding  # noqa: PLC0415
    from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

    nodes_by_sheet = {h.honoree_sheet_id: ensure_node_for_sheet(h.honoree_sheet) for h in honorees}
    nodes = set(nodes_by_sheet.values())
    if len(nodes) < 2:  # noqa: PLR2004 — a wedding takes two
        return
    kin_ids = {node.pk for node in nodes}
    betrothal = (
        Betrothal.objects.filter(
            Q(kinsperson_a__in=kin_ids) & Q(kinsperson_b__in=kin_ids),
            broken_at__isnull=True,
            wed_at__isnull=True,
        )
        .order_by("created_at")
        .first()
    )
    members = sorted(nodes, key=lambda node: node.pk)
    new_union = open_wedlock_union_among(members) is None
    try:
        if betrothal is not None and betrothal.is_active:
            union = solemnize_wedding(betrothal).union
        else:
            shown = {nodes_by_sheet[h.honoree_sheet_id].pk: h.shown_name for h in honorees}
            union = record_marriage(members, started_at=timezone.now(), shown=shown)
    except (HousesServiceError, KinshipServiceError) as exc:
        raise CeremonyError(str(exc), user_message=exc.user_message) from exc
    # The faces the rite named (#5403); a removed one reads as the primary, so nothing hides.
    faces = [h.honoree_persona or h.honoree_sheet.primary_persona for h in honorees]
    record_union_faces(union, faces, new_union=new_union)


def _record_coronation(ceremony: Ceremony, honoree: CeremonyHonoree) -> None:
    """CORONATION rite (#2358): mint the permanent (honoree, title) record.

    Solemnize-only — no title mechanics fire here (overnight ruling 4); the
    honoree already holds ``ceremony.title`` (verified at open). The
    UniqueConstraint on ``Coronation`` is the real one-off-per-title
    enforcement; ``_validate_coronation_open`` is the friendly pre-check, so
    this ``IntegrityError`` path is only reachable via a race.
    """
    from world.ceremonies.models import Coronation  # noqa: PLC0415

    if Coronation.objects.filter(ceremony=ceremony).exists():
        return  # an earlier try at this rite crowned them and then failed (#5710)
    try:
        Coronation.objects.create(
            ceremony=ceremony,
            honoree_sheet=honoree.honoree_sheet,
            honoree_persona=honoree.honoree_persona,
            honoree_face_name=honoree.shown_name,
            title=ceremony.title,
        )
    except IntegrityError as exc:
        msg = f"{honoree.shown_name} has already been crowned for {ceremony.title}."
        raise CeremonyError(msg) from exc


def execute_will(character_sheet: "CharacterSheet") -> None:
    """Execute the deceased's estate — the funeral door of #1985.

    A funeral's finish calls this per honoree. Delegates to the single
    idempotent settlement path; an already-settled (or never-opened) estate
    is a quiet no-op, so honoring a long-dead character stays safe.
    """
    from world.estates.constants import SettlementDoor  # noqa: PLC0415
    from world.estates.services import execute_settlement  # noqa: PLC0415

    execute_settlement(character_sheet, via=SettlementDoor.FUNERAL)


def open_funeral_for(character_sheet: "CharacterSheet") -> Ceremony | None:
    """The OPEN funeral honoring this character, if any (the ghost container)."""
    return Ceremony.objects.filter(
        status=CeremonyStatus.OPEN,
        ceremony_type__key=CeremonyTypeKey.FUNERAL,
        honorees__honoree_sheet=character_sheet,
    ).first()


def respond_to_seance_offer(
    offer: "SeanceManifestationOffer", *, account: object, accept: bool
) -> "SeanceManifestationOffer":
    """Accept or decline a pending seance manifestation offer (#2393).

    ``account`` must be the offer's honoree's own controlling account (verified
    via ``account_for_sheet``'s current-tenure walk — ``tenure.end_date IS
    NULL`` — not "currently available"; retiring a character does not end
    their tenure, so this still resolves correctly for a retired honoree,
    unlike ``get_available_characters()``, which additionally filters out
    anything ``is_retired``). Accepting physically moves the honoree's
    character object to the ceremony's location — this is what makes the
    location check in both ``GhostWindowPrerequisite`` and
    ``Account.can_puppet_for_seance`` satisfiable regardless of where the
    character was left (a ghost pinned to a death scene, or a retired
    character nobody has been able to move since).
    """
    from world.magic.services.gain import account_for_sheet  # noqa: PLC0415

    sheet = offer.ceremony_honoree.honoree_sheet
    if account_for_sheet(sheet) != account:
        msg = _ERR_NOT_YOUR_CHARACTER
        raise SeanceOfferError(msg)
    if offer.status != SeanceOfferStatus.PENDING:
        msg = _ERR_OFFER_ALREADY_ANSWERED
        raise SeanceOfferError(msg)
    if offer.ceremony_honoree.ceremony.status != CeremonyStatus.OPEN:
        msg = "That seance has already closed."
        raise SeanceOfferError(msg)

    offer.status = SeanceOfferStatus.ACCEPTED if accept else SeanceOfferStatus.DECLINED
    offer.responded_at = timezone.now()
    offer.save(update_fields=["status", "responded_at"])

    if accept:
        character = sheet.character
        destination = offer.ceremony_honoree.ceremony.location.objectdb
        if character.location != destination:
            character.move_to(destination, quiet=True)
    return offer


def pending_seance_offers_for_account(account: object) -> "QuerySet[SeanceManifestationOffer]":
    """PENDING seance offers addressed to any character this account has ever held (#2393).

    Reachable even for an account whose sole character is retired (and thus
    absent from get_available_characters) — the point of this surface.
    """
    from world.ceremonies.models import SeanceManifestationOffer  # noqa: PLC0415

    return _shown_offers(
        SeanceManifestationOffer.objects.filter(
            played_by(account, "ceremony_honoree__honoree_sheet"),
            status=SeanceOfferStatus.PENDING,
        )
        .select_related("ceremony_honoree__honoree_sheet", "ceremony_honoree__ceremony")
        .distinct()
    )


def respond_to_conversion_offer(
    offer: "WorshipConversionOffer", *, account: object, accept: bool, sincere: bool = True
) -> "WorshipConversionOffer":
    """Accept or decline a pending public-conversion offer (#2361, Ratified amendment #1a).

    Mirrors ``respond_to_seance_offer``'s account-authorized shape — ``account``
    must be the offer's honoree's own controlling account. Accepting records the
    heart-vs-lip-service choice (Ratified amendment #2) right here on the offer;
    the actual ``WorshipDeclaration`` repoint happens later, at ceremony finish
    (``finish_ceremony``'s CONVERSION branch reads this row). Declining leaves the
    convert's worship completely untouched — the officiant's rite still concludes,
    it just honors nothing for them (mirrors a declined Seance offer). Unlike a
    Seance accept, nothing physically moves — a conversion has no manifestation
    window to open.
    """
    from world.magic.services.gain import account_for_sheet  # noqa: PLC0415

    sheet = offer.ceremony_honoree.honoree_sheet
    if account_for_sheet(sheet) != account:
        msg = _ERR_NOT_YOUR_CHARACTER
        raise ConversionOfferError(msg)
    if offer.status != ConversionOfferStatus.PENDING:
        msg = _ERR_OFFER_ALREADY_ANSWERED
        raise ConversionOfferError(msg)
    if offer.ceremony_honoree.ceremony.status != CeremonyStatus.OPEN:
        msg = "That conversion rite has already closed."
        raise ConversionOfferError(msg)

    offer.status = ConversionOfferStatus.ACCEPTED if accept else ConversionOfferStatus.DECLINED
    offer.is_sincere = bool(sincere) if accept else None
    offer.responded_at = timezone.now()
    offer.save(update_fields=["status", "is_sincere", "responded_at"])
    return offer


def pending_conversion_offers_for_account(
    account: object,
) -> "QuerySet[WorshipConversionOffer]":
    """Pending offers for characters currently held by the account, on open rites.

    Mirrors ``pending_seance_offers_for_account`` (#2393). A rite that concluded or
    was abandoned before the convert answered leaves its offer PENDING, and an answer
    to it is refused, so the inbox leaves it out (#3657 tranche 16).
    """
    from world.ceremonies.models import WorshipConversionOffer  # noqa: PLC0415
    from world.roster.models import RosterTenure  # noqa: PLC0415

    active_sheet_ids = RosterTenure.objects.filter(
        player_data__account=account, end_date__isnull=True
    ).values("roster_entry__character_sheet_id")

    return _shown_offers(
        WorshipConversionOffer.objects.filter(
            status=ConversionOfferStatus.PENDING,
            ceremony_honoree__ceremony__status=CeremonyStatus.OPEN,
            ceremony_honoree__honoree_sheet_id__in=active_sheet_ids,
        ).select_related("ceremony_honoree__honoree_sheet", "ceremony_honoree__ceremony")
    )


def respond_to_wedding_consent_offer(
    offer: "WeddingConsentOffer", *, account: object, accept: bool
) -> "WeddingConsentOffer":
    """Accept or decline a pending wedding consent offer (#2358).

    Ratified 2026-08-15: the officiant's ``open_ceremony`` call creates one of
    these per spouse honoree at ceremony START; both must reach ACCEPTED
    before ``finish_ceremony``'s WEDDING branch may solemnize (union + pact
    mint at FINISH, never before). A DECLINE here aborts the whole ceremony —
    ``abandon_ceremony`` (ABANDONED, no union minted) — rather than leaving it
    stuck waiting on an answer that will never come.
    """
    from world.magic.services.gain import account_for_sheet  # noqa: PLC0415

    sheet = offer.ceremony_honoree.honoree_sheet
    if account_for_sheet(sheet) != account:
        msg = _ERR_NOT_YOUR_CHARACTER
        raise SeanceOfferError(msg)
    if offer.status != SeanceOfferStatus.PENDING:
        msg = _ERR_OFFER_ALREADY_ANSWERED
        raise SeanceOfferError(msg)
    ceremony = offer.ceremony_honoree.ceremony
    if ceremony.status != CeremonyStatus.OPEN:
        msg = "That wedding has already concluded."
        raise SeanceOfferError(msg)

    offer.status = SeanceOfferStatus.ACCEPTED if accept else SeanceOfferStatus.DECLINED
    offer.responded_at = timezone.now()
    offer.save(update_fields=["status", "responded_at"])

    if not accept:
        abandon_ceremony(ceremony=ceremony)
    return offer


def pending_wedding_consent_offers_for_account(
    account: object,
) -> "QuerySet[WeddingConsentOffer]":
    """PENDING wedding consent offers addressed to any character this account holds (#2358)."""
    from world.ceremonies.models import WeddingConsentOffer  # noqa: PLC0415

    return _shown_offers(
        WeddingConsentOffer.objects.filter(
            played_by(account, "ceremony_honoree__honoree_sheet"),
            status=SeanceOfferStatus.PENDING,
        )
        .select_related("ceremony_honoree__honoree_sheet", "ceremony_honoree__ceremony")
        .distinct()
    )


def _require_open(ceremony: Ceremony) -> None:
    if ceremony.status != CeremonyStatus.OPEN:
        msg = "This ceremony has already concluded."
        raise CeremonyError(msg)


def _resolve_conversion_confirmation(
    honoree: CeremonyHonoree, sincere: bool | None
) -> tuple[bool, bool]:
    """Whether a CONVERSION honoree's rite is confirmed, and their heart-vs-lip choice.

    Self-officiated (the convert leading their own rite, Ratified amendment #1b)
    needs no consent offer — confirmed unconditionally; the ``sincere`` kwarg
    passed to ``finish_ceremony`` carries their choice (defaults True/sincere
    when unspecified). A PC-officiated conversion (amendment #1a) gates on the
    honoree's own ``WorshipConversionOffer``: confirmed only once ACCEPTED, and
    the choice recorded there at accept time governs — the officiant's
    ``sincere`` kwarg is never consulted for this route (only the convert's own
    account may set their inward truth).
    """
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        offer = honoree.conversion_offer
    except ObjectDoesNotExist:
        return True, True if sincere is None else sincere
    if offer.status != ConversionOfferStatus.ACCEPTED:
        return False, False
    return True, bool(offer.is_sincere)


def _award_honoree(  # noqa: PLR0913 — keyword-only; each arg is a distinct tally input
    honoree: CeremonyHonoree,
    *,
    ceremony: Ceremony,
    speeches: list,
    base: int,
    multiplier: int,
    speech_prestige_base: int,
    sincere: bool | None,
) -> int | None:
    """Resolve one honoree's deed (title/archetypes/scene), mint it, tally prestige.

    Returns the awarded amount, or ``None`` for a CONVERSION honoree whose
    conversion wasn't confirmed (declined/still-pending offer) — the caller skips
    them entirely, no deed minted, no worship repoint.
    """
    title = f"Honored at a {ceremony.ceremony_type.name.lower()}"
    archetypes = None
    deed_scene = None
    if ceremony.ceremony_type.key == CeremonyTypeKey.CONVERSION:
        outcome = _convert_honoree_if_confirmed(honoree, ceremony, sincere)
        if outcome is None:
            return None
        title, archetypes, deed_scene = outcome

    speech_levels = sum(
        max(s.success_level or 0, 0)
        for s in speeches
        if s.target_honoree_id is None or s.target_honoree_id == honoree.pk
    )
    amount = (base + speech_levels * speech_prestige_base) * multiplier // 100
    _mint_ceremony_deed(
        honoree.honoree_sheet,
        title,
        archetypes=archetypes,
        scene=deed_scene,
        persona=honoree.honoree_persona,
    )
    honoree.prestige_awarded = amount
    honoree.save(update_fields=["prestige_awarded"])
    return amount


def _convert_honoree_if_confirmed(
    honoree: CeremonyHonoree, ceremony: Ceremony, sincere: bool | None
) -> "tuple[str, list[PhilosophicalArchetype], object | None] | None":
    """Repoint a CONVERSION honoree's worship if their conversion is confirmed.

    Returns ``(deed_title, archetypes, scene)`` for ``finish_ceremony``'s per-honoree
    deed mint, or ``None`` when the honoree declined/never answered — the caller
    skips minting anything for them entirely. Side-effects (the actual
    ``convert_public_worship`` repoint) only happen on the confirmed path.
    """
    confirmed, honoree_is_sincere = _resolve_conversion_confirmation(honoree, sincere)
    if not confirmed:
        return None
    from world.worship.services import convert_public_worship  # noqa: PLC0415

    archetypes = _conversion_archetypes(honoree.honoree_sheet, ceremony.presented_being)
    convert_public_worship(
        honoree.honoree_sheet, ceremony.presented_being, is_sincere=honoree_is_sincere
    )
    title = f"Converted to {ceremony.presented_being.name}"
    return title, archetypes, ceremony.scene


def _conversion_archetypes(
    sheet: "CharacterSheet", new_being: "WorshippedBeing"
) -> "list[PhilosophicalArchetype]":
    """PLACEHOLDER content mapping (#2361): archetype tags for the scandal fork.

    Reuses the existing Apostate-authored scandal vocabulary (#1464) — a
    conversion AWAY from an already-declared public faith reads as a broken vow
    ("Treacherous Scandal") regardless of which being it moves to or from;
    per-tradition/per-being framing (a specific "Heretical" vs "Pious" split)
    would mean minting new ``PhilosophicalArchetype`` rows into that closed,
    curated vocabulary, which this pass does not do — flagged for Apostate if a
    finer split is wanted later. A first public declaration (no prior public
    faith to betray) carries NO archetype tag, so ``route_deed_reach``'s
    archetype-required guard skips the scandal fork for it entirely — converting
    from nothing isn't a betrayal of anything.
    """
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.societies.models import PhilosophicalArchetype  # noqa: PLC0415

    try:
        declaration = sheet.worship_declaration
    except ObjectDoesNotExist:
        return []
    if declaration.public_being_id is None or declaration.public_being_id == new_being.pk:
        return []
    archetype = PhilosophicalArchetype.objects.filter(name=_CONVERSION_BETRAYAL_ARCHETYPE).first()
    return [archetype] if archetype is not None else []


def _mint_ceremony_deed(
    sheet: "CharacterSheet",
    title: str,
    *,
    archetypes: "list[PhilosophicalArchetype] | None" = None,
    scene=None,
    persona=None,
) -> None:
    """Mint a solo deed through the legend engine (renown flows from there).

    ``persona`` is the face the deed is credited to (#5403): the officiant's own, or the
    face the rite names for an honoree. A removed face falls back to the primary one.

    ``archetypes``/``scene`` (#2361) pass straight through to
    ``create_solo_deed`` — untouched (None) for every ceremony type except
    CONVERSION, whose scandal framing needs the #1464 reach fork
    (``route_deed_reach``) to fire. ``create_solo_deed`` already no-ops the
    fork when ``scene`` is None or ``archetypes`` is empty, so this is a pure
    additive extension — every other caller's behavior is unchanged.
    """
    from world.societies.models import LegendSourceType  # noqa: PLC0415
    from world.societies.services import create_solo_deed  # noqa: PLC0415

    persona = persona or sheet.primary_persona
    if persona is None:
        return
    source_type, _ = LegendSourceType.objects.get_or_create(
        name=CEREMONY_LEGEND_SOURCE,
        defaults={"description": "Rites and ceremonies — honors spoken over the worthy."},
    )
    # #3463 — a rite that risked nothing is worth no song, so the deed is
    # minted at ZERO rather than not minted at all. The row itself is
    # load-bearing: a conversion ceremony's deed is what carries the
    # scandal archetypes that route the #1464 fork, and removing it breaks
    # the scandal system outright (caught by
    # ConversionScandalForkTests erroring, not merely failing).
    #
    # Same shape as the crime deeds in doors.py / inventory.py: keep the row
    # for what rides on it, drop the Legend. The honoree's prestige
    # (base_honoree_prestige + offering prestige) is computed separately and
    # is untouched — a great ceremony still confers standing, just not might.
    # A rite that genuinely endangered the celebrant reaches Legend through
    # the stakes settlement seam, at a real station.
    create_solo_deed(
        persona,
        title,
        source_type,
        0,
        description="A deed from a ceremony.",
        archetypes=archetypes,
        scene=scene,
    )


# ---------------------------------------------------------------------------
# Sacrifices outside a ceremony (#4333 slice 2, design 2)
# ---------------------------------------------------------------------------


def _sacrifice_site(
    sheet: "CharacterSheet", being: "WorshippedBeing | None"
) -> "tuple[WorshippedBeing, str]":
    """The being a sacrifice here goes to, and "shrine" or "temple".

    A shrine in the room or a temple over it qualifies, each for its own being.
    With both present for different beings, ``being`` chooses. A named stewarded
    being refuses anyone not seated at its table, and takes a member's sacrifice
    anywhere, with no site ("" in place of "shrine" or "temple", #4333 slice 4).
    """
    from world.worship.exceptions import SacrificeRefused  # noqa: PLC0415
    from world.worship.pledge_services import holy_sites_here  # noqa: PLC0415
    from world.worship.steward_services import (  # noqa: PLC0415
        stewarded_by_table_of,
        stewarded_refusal,
    )

    if being is not None:
        refusal = stewarded_refusal(sheet, being)
        if refusal:
            raise SacrificeRefused(refusal)
    sites = holy_sites_here(sheet)
    if being is not None:
        sites = [site for site in sites if site.being.pk == being.pk]
        if not sites and stewarded_by_table_of(sheet, being):
            # A stewarded being takes a member's sacrifice anywhere (design 2).
            return being, ""
    if not sites:
        msg = (
            f"There is no shrine or temple of {being.name} here."
            if being is not None
            else "There is no shrine or temple here to sacrifice at."
        )
        raise SacrificeRefused(msg)
    if len({site.being.pk for site in sites}) > 1:
        msg = "This place is holy to more than one being; name the one you sacrifice to."
        raise SacrificeRefused(msg)
    return sites[0].being, sites[0].site


def _requests_filled(
    details: "PledgeDetails | None", item_instances: "list[ItemInstance]"
) -> "dict[int, RequestedItem]":
    """The pledge request each item given up at a shrine fills, by item pk (#4530).

    Only the open pledge's own requests count at a shrine, each until its quantity is
    filled across the pledge; with no open pledge to the being nothing is requested.
    """
    from world.worship.invocation_services import get_devotion_config  # noqa: PLC0415
    from world.worship.request_services import (  # noqa: PLC0415
        assign_requests,
        given_counts,
        pledge_requests,
    )

    if details is None:
        return {}
    rows = pledge_requests(details)
    if not rows:
        return {}
    filled = given_counts(rows, details)
    return assign_requests(rows, item_instances, filled=filled, config=get_devotion_config())


def _hear_player_line(
    persona: "Persona",
    line: str,
    location: "ObjectDB | None",  # noqa: OBJECTDB_PARAM - the room the line is heard in
) -> None:
    """The giver's own line, verbatim, heard in the room after the system lines (#4530)."""
    from world.worship.pledge_services import broadcast_room_line  # noqa: PLC0415

    if line:
        broadcast_room_line(persona, line, location=location)


def _roll_item(
    sheet: "CharacterSheet", target: "WorshippedBeing", reading: ItemReading
) -> "tuple[CheckOutcome | None, int]":
    """Roll one counted item's sacrifice check, eased by its meaning: (outcome, difficulty).

    A roll a requested item eased cannot botch: a Critical Failure lands as Failure (#4530).
    """
    from world.worship.sacrifice_services import (  # noqa: PLC0415
        lift_botch,
        roll_sacrifice,
        sacrifice_difficulty,
    )

    difficulty = sacrifice_difficulty(sheet, target, reading.effective_points)
    outcome = roll_sacrifice(sheet, target, difficulty).outcome
    if reading.request is not None:
        outcome = lift_botch(outcome)
    return outcome, difficulty


def _pay_sacrifice(
    sheet: "CharacterSheet",
    target: "WorshippedBeing",
    offering: CeremonyOffering,
    *,
    counted: bool,
    outcome: "CheckOutcome | None",
) -> "SacrificedItem":
    """Pay a sacrifice's favor: the SACRIFICE award for its roll, through ``bump_devotion``
    (the earning rate, and credit to an open pledge). A sacrifice that did not count, or
    whose tier pays nothing, writes no favor."""
    from world.worship.constants import PledgeCreditSource  # noqa: PLC0415
    from world.worship.pledge_services import sacrifice_calculation  # noqa: PLC0415
    from world.worship.sacrifice_services import sacrifice_award  # noqa: PLC0415
    from world.worship.services import bump_devotion  # noqa: PLC0415
    from world.worship.types import FavorSource, SacrificedItem  # noqa: PLC0415

    base = sacrifice_award(outcome) if counted else 0
    credited, rate, owed_paid = 0, 100, 0
    if base > 0:
        bump = bump_devotion(
            sheet,
            target,
            base,
            source=FavorSource(kind=PledgeCreditSource.SACRIFICE, offering=offering),
        )
        credited, rate = bump.credited, bump.earning_rate_percent
        owed_paid = bump.owed_paid
    return SacrificedItem(
        name=offering.item_name,
        credited=credited,
        calculation=sacrifice_calculation(
            offering, base=base - owed_paid, rate=rate, credited=credited, owed_paid=owed_paid
        ),
    )


def _refuse_natural_weapons(item_instances: "list[ItemInstance]") -> None:
    """A ceremony offering never takes a natural weapon (#4898): it is part of the body."""
    from world.items.exceptions import NaturalWeaponNotRemovable  # noqa: PLC0415
    from world.items.services.natural_weapons import is_natural_weapon  # noqa: PLC0415

    if any(is_natural_weapon(instance) for instance in item_instances):
        message = NaturalWeaponNotRemovable.user_message
        raise CeremonyError(message, user_message=message)


def _validate_sacrifice_items(
    sheet: "CharacterSheet", item_instances: "list[ItemInstance]"
) -> None:
    """Refuse the whole sacrifice if any item is not carried by its giver, or is a natural
    weapon (#4898), which is part of the body."""
    from world.items.exceptions import NaturalWeaponNotRemovable  # noqa: PLC0415
    from world.items.services.natural_weapons import is_natural_weapon  # noqa: PLC0415
    from world.worship.exceptions import SacrificeRefused  # noqa: PLC0415

    for instance in item_instances:
        if instance.game_object is None or instance.game_object.location != sheet.character:
            msg = f"You are not carrying {instance}."
            raise SacrificeRefused(msg)
        if is_natural_weapon(instance):
            raise SacrificeRefused(NaturalWeaponNotRemovable.user_message)


def _roll_counted_sacrifice(
    sheet: "CharacterSheet",
    target: "WorshippedBeing",
    reading: ItemReading,
    slots_left: int,
) -> tuple["CheckOutcome | None", int | None, int]:
    """Roll a qualifying item and close the week's remaining slots on a botch."""
    from world.worship.sacrifice_services import is_botch  # noqa: PLC0415

    if reading.effective_points <= 0 or slots_left <= 0:
        return None, None, slots_left
    outcome, difficulty = _roll_item(sheet, target, reading)
    return outcome, difficulty, 0 if is_botch(outcome) else slots_left - 1


def sacrifice_items(
    sheet: "CharacterSheet",
    item_instances: "list[ItemInstance]",
    *,
    being: "WorshippedBeing | None" = None,
    player_line: str = "",
) -> "SacrificeOutcome":
    """Give items up to a being at its shrine or temple, outside a ceremony (#4500).

    A sacrifice is a check eased by what each item means to the one giving it up, never
    by its price. Each item is read once (``read_item``: meaning points, doubled when it
    carries a facet the being favors). An item with no points is given up with no roll, no
    favor and no pool grant, and does not use the week's limit
    (``DevotionConfig.sacrifices_per_week``, shared with ceremonies; a Critical Failure
    closes the being's hand to the character for the week). Each item with points and a
    place in the limit rolls the invocation check type, eased by its points; the outcome
    tier selects the SACRIFICE ``FavorOutcomeAward`` that is the base favor, and
    ``bump_devotion`` then applies the earning rate and credits an open pledge to the
    being. A counted item also feeds the pool (``give_up_item``), whatever the roll. Each
    item writes a ``CeremonyOffering`` with ``being`` set, the open pledge (if it is to
    this being), the recorded facet, the roll and the item's signals, and one room line:
    "<name> sacrifices <item> at <being>'s shrine." ``player_line`` (#4530) is the giver's
    own line: kept on each offering and heard in the room, verbatim, after the system lines.
    """
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
    from world.worship.exceptions import SacrificeRefused  # noqa: PLC0415
    from world.worship.invocation_services import MSG_NOT_CONFIGURED  # noqa: PLC0415
    from world.worship.pledge_services import broadcast_room_line, open_pledge_for  # noqa: PLC0415
    from world.worship.sacrifice_services import (  # noqa: PLC0415
        sacrifice_configured,
        sacrifice_slots_left,
    )
    from world.worship.types import SacrificedItem, SacrificeOutcome  # noqa: PLC0415

    if not item_instances:
        msg = "Sacrifice what?"
        raise SacrificeRefused(msg)
    if being is not None and not being.is_active:
        raise SacrificeRefused
    target, site = _sacrifice_site(sheet, being)
    character = sheet.character
    _validate_sacrifice_items(sheet, item_instances)
    persona = active_persona_for_sheet(sheet)
    details = open_pledge_for(sheet)
    if details is not None and details.pledge.being_id != target.pk:
        details = None
    facets = favored_facets_by_item(target, item_instances)
    requested = _requests_filled(details, item_instances)
    # Read every item first: the holder is cleared when one is destroyed, and a being
    # with no check type configured must refuse before anything is given up.
    readings = [
        read_item(i, sheet, facet=facets.get(i.pk), being=target, request=requested.get(i.pk))
        for i in item_instances
    ]
    if any(r.effective_points > 0 for r in readings) and not sacrifice_configured(target):
        raise SacrificeRefused(MSG_NOT_CONFIGURED)
    week = get_current_game_week()
    slots_left = sacrifice_slots_left(sheet, target, game_week=week)
    sacrificed: list[SacrificedItem] = []
    line = player_line.strip()[:PLAYER_LINE_MAX_LENGTH]
    with transaction.atomic():
        for instance, reading in zip(item_instances, readings, strict=True):
            counted = reading.effective_points > 0 and slots_left > 0
            outcome, difficulty, slots_left = _roll_counted_sacrifice(
                sheet, target, reading, slots_left
            )
            where = f"at {target.name}'s {site}" if site else f"to {target.name}"
            offered = give_up_item(
                instance,
                target,
                reading=reading,
                counted=counted,
                granted_by=sheet,
                reason=f"sacrifice:{site}",
            )
            offering = CeremonyOffering.objects.create(
                being=target,
                pledge_details=details,
                facet=reading.facet,
                item_name=offered.name,
                item_value=offered.value,
                item_legend_value=offered.legend_value,
                worship_grant=offered.worship_grant,
                offered_by=persona,
                outcome_tier=outcome,
                difficulty_points=difficulty,
                game_week=week,
                counted=counted,
                player_line=line,
            )
            write_offering_signals(offering, reading)
            sacrificed.append(
                _pay_sacrifice(sheet, target, offering, counted=counted, outcome=outcome)
            )
            broadcast_room_line(
                persona,
                f"{persona.name} sacrifices {offered.name} {where}.",
                location=character.location,
            )
        _hear_player_line(persona, line, character.location)
    return SacrificeOutcome(being=target, site=site, items=sacrificed)

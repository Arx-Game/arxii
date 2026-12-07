"""
Serializers for the character sheets API.

NOTE: This endpoint currently serves the full character sheet as a single
response.  The builder architecture (per-section prefetch declarations +
builder functions) naturally supports splitting into per-section endpoints
in the future when the frontend needs it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
import contextlib
from typing import TYPE_CHECKING, Any

from django.core.exceptions import ObjectDoesNotExist
from django.db import models
from django.db.models import Model, QuerySet, prefetch_related_objects
from django.db.models.query import Prefetch
from django.utils import timezone
from evennia.objects.models import ObjectDB
from rest_framework import serializers
from rest_framework.request import Request

from world.character_creation.constants import OriginStoryState
from world.character_sheets.models import (
    CharacterSheet,
    Gender,
    Heritage,
    MoodOption,
    PlateInk,
    Profile,
    ProfileTextVersion,
    Pronouns,
)
from world.character_sheets.services import can_edit_character_sheet, can_edit_npc_sheet
from world.character_sheets.types import (
    SHEET_ACCESS_MASKED,
    SHEET_VISIBILITY_RANK,
    ActorSheetSection,
    AnimaRitualSection,
    AppearanceSection,
    AuraData,
    AuraShareEntry,
    AuraThemingData,
    BeatEntry,
    BonusGroupEntry,
    BonusRowEntry,
    BonusSourceEntry,
    CombatStyleSection,
    CovenantRoleEntry,
    DistinctionEntry,
    EnemyEntry,
    FormTraitEntry,
    GiftEntry,
    GlimpseTagEntry,
    GoalEntry,
    IdentitySection,
    IdNameRef,
    IntroductionEntry,
    KeyringEntry,
    KnownForEntry,
    KnownUltimateEntry,
    LookEntry,
    MagicCheckSection,
    MagicSection,
    MentorBondEntry,
    MotifResonanceEntry,
    MotifSection,
    NaturalWeaponEntry,
    OrgDomainEntry,
    OrgMembershipEntry,
    OrgReputationEntry,
    OriginSlotEntry,
    PathDetailSection,
    PathHistoryEntry,
    PersonaEntry,
    ProfileTextField,
    PronounsData,
    QuirkEntry,
    ResonanceBalanceEntry,
    SheetVisibility,
    SkillEntry,
    SkillRef,
    SpecializationEntry,
    StaffCovenantRoleRow,
    StaffEditFields,
    StaffEditRows,
    StaffHeldDistinction,
    StaffMarking,
    StaffMentorBondRow,
    StaffOptionRow,
    StaffPersonaRow,
    StaffReputationRow,
    StaffTieLabelRow,
    StaffTieRow,
    StaffTieSideRow,
    StaffTitleRow,
    StandingSection,
    StorySection,
    StrikingFeatureEntry,
    TechniqueEntry,
    ThemingSection,
    TieCardEntry,
    TieLabelEntry,
    UnknownLineEntry,
    VacancyRef,
    WornEntry,
)
from world.classes.models import Path, PathStage
from world.conditions.models import ConditionInstance
from world.conditions.thumbnail_services import persona_face_url, placeholder_portrait_url
from world.covenants.models import CharacterCovenantRole, MentorBond
from world.covenants.services import sworn_name
from world.distinctions.models import CharacterDistinction
from world.distinctions.types import held_distinction_sort_key
from world.forms.models import Build
from world.forms.services.appearance import real_reading, shown_reading, unknown_box_lines
from world.forms.services.striking import striking_features
from world.forms.types import FaceClaims, FaceReading
from world.game_clock.serializers import IcDateDisplayField
from world.game_clock.services import format_ic_month_day
from world.items.models import EquippedItem, ItemFacet, ItemInstance
from world.items.services.visibility import compute_worn_visibility
from world.locations.constants import LocationRole
from world.locations.models import LocationTenancy
from world.magic.constants import AcquisitionOrigin
from world.magic.models import (
    CharacterAura,
    CharacterGift,
    CharacterGlimpseTag,
    CharacterTechnique,
    KnownUltimate,
    Motif,
    MotifResonance,
    MotifResonanceAssociation,
    MotifResonanceStyle,
    TechniqueVariant,
    aura_shares_prefetch,
)
from world.magic.models.aura import share_lead_key
from world.magic.services.glimpse import player_can_finish_glimpse
from world.magic.services.magic_skills import path_magic_skill
from world.magic.services.technique_effects import technique_payload_prefetches
from world.magic.services.technique_forms import (
    available_technique_forms,
    next_perks_by_technique,
    technique_perks_by_technique,
    technique_price_payload,
)
from world.magic.services.technique_personalization import (
    hold_display_name,
    price_components_by_price,
)
from world.progression.models import CharacterPathHistory
from world.realms.models import Realm
from world.roster.models import Family, RosterTenure
from world.roster.services.gallery import gallery_for, look_url, portrait_url
from world.scenes.constants import PersonaType
from world.scenes.models import Persona
from world.scenes.persona_display import kit_hides_written_description, mask_description
from world.secrets.entry_visibility import (
    entries_shown_to_others,
    rumor_levels,
    visibility_keys_of,
)
from world.secrets.own import own_secret_entries
from world.skills.models import CharacterSpecializationValue, Skill
from world.skills.services import is_skill_at_xp_boundary, skill_rating
from world.societies.constants import MembershipFavor
from world.societies.houses.models import Domain
from world.societies.models import OrganizationMembership, OrganizationReputation
from world.societies.reputation_reasons import reason_lines_by_reputation
from world.species.models import Species
from world.tarot.models import TarotCard
from world.traits.models import CharacterTraitValue, TraitType

if TYPE_CHECKING:
    from world.mechanics.types import BonusGroup


class OriginSlotInputSerializer(serializers.Serializer):
    """Input for CharacterSheetViewSet.set-origin-slot (#2478, #3617)."""

    slot_id = serializers.IntegerField()
    value = serializers.CharField(allow_blank=True)
    choice_id = serializers.IntegerField(required=False, allow_null=True)


class OriginSlotClearSerializer(serializers.Serializer):
    """Input for CharacterSheetViewSet.clear-origin-slot (#2478)."""

    slot_id = serializers.IntegerField()


class MaturationSpendInputSerializer(serializers.Serializer):
    """Input for CharacterSheetViewSet.spend-maturation-point (#2756)."""

    trait_id = serializers.IntegerField()


class MaturationStatEntrySerializer(serializers.Serializer):
    """One spendable stat row in the maturation panel (#2756)."""

    trait_id = serializers.IntegerField()
    name = serializers.CharField()
    value = serializers.IntegerField()
    at_cap = serializers.BooleanField()


class MaturationStateSerializer(serializers.Serializer):
    """Response for CharacterSheetViewSet.maturation (#2756): the spend panel state."""

    available_points = serializers.IntegerField()
    stat_cap = serializers.IntegerField(allow_null=True)
    matured_years = serializers.IntegerField()
    # Null once the last milestone (75) is behind the character (#3635).
    next_milestone_year = serializers.IntegerField(allow_null=True)
    stats = MaturationStatEntrySerializer(many=True)


class CharacterXPLedgerSerializer(serializers.Serializer):
    """Response for CharacterSheetViewSet.xp-ledger (#3748): what this character cost.

    XP is spent by the account, so these are attribution totals, not a balance —
    ``spent`` can exceed ``earned`` when a player invests XP earned elsewhere.
    """

    earned = serializers.IntegerField()
    spent = serializers.IntegerField()
    locked = serializers.IntegerField()


class StatPointStateSerializer(serializers.Serializer):
    """Response for CharacterSheetViewSet.stat-points (#3001): the level spend panel.

    Reuses ``MaturationStatEntrySerializer`` rows and the maturation input
    serializer for spends — one stat-row shape across both point pools.
    """

    available_points = serializers.IntegerField()
    stat_cap = serializers.IntegerField(allow_null=True)
    level = serializers.IntegerField()
    stats = MaturationStatEntrySerializer(many=True)


# --- Tiny helpers for nested {id, name} representations ---


def _id_name(obj: Model, name_field: str = "name") -> IdNameRef:
    """Return ``{id, name}`` for a model instance."""
    return IdNameRef(id=obj.pk, name=getattr(obj, name_field))


def _id_name_or_null(obj: Model | None, name_field: str = "name") -> IdNameRef | None:
    """Return ``{id, name}`` or ``None`` when the FK is nullable."""
    if obj is None:
        return None
    return _id_name(obj, name_field)


# --- Shared prefetch constants (used by multiple builders) ---

_SHARED_PATH_HISTORY_PREFETCH = Prefetch(
    "path_history",
    # The style's skill is the one the character's magic check adds (#5394).
    queryset=CharacterPathHistory.objects.select_related(
        "path", "path__style", "path__style__skill"
    ).order_by("-selected_at"),
    to_attr="cached_path_history",
)

# --- Per-section prefetch declarations + builder functions ---

_CAN_EDIT_SELECT_RELATED: tuple[str, ...] = ("roster_entry",)
_CAN_EDIT_PREFETCH_RELATED: tuple[str | Prefetch, ...] = (
    Prefetch(
        "roster_entry__tenures",
        queryset=RosterTenure.objects.select_related("player_data__account").order_by(
            "-start_date"
        ),
        to_attr="cached_tenures",
    ),
)

_IDENTITY_SELECT_RELATED: tuple[str, ...] = (
    "gender",
    "species",
    # #1270 — concept/quote + lineage (heritage/family/tarot/origin) now read through the
    # presented face's profile; the revealed case reads them off true_profile.
    "true_profile",
    "true_profile__heritage",
    "true_profile__family",
    "true_profile__tarot_card",
    "true_profile__origin_realm",
    # #2355 — public worship on the identity section (reverse OneToOne + its being).
    "worship_declaration__public_being",
    # #2994 — owner/staff-only declared mood.
    "current_mood",
)
_IDENTITY_PREFETCH_RELATED: tuple[str | Prefetch, ...] = (
    _SHARED_PATH_HISTORY_PREFETCH,
    # #3898 — the Beginnings the presented profile holds, for the identity section.
    "true_profile__beginnings",
)


def _presented_bio_fields(bio_profile: Profile | None) -> tuple[str, str, dict]:
    """Resolve the presented bio + lineage fields from a bio profile.

    Args:
        bio_profile: The presented face's Profile (the real ``true_profile``
            for a revealed identity, a cover persona's fabricated profile for
            an anonymous face, or None).

    Returns:
        A (concept, quote, lineage) tuple where ``lineage`` is a dict of
        family / heritage / tarot_card / origin (each None when bio_profile
        is None).
    """
    if bio_profile is None:
        return (
            "",
            "",
            {
                "family": None,
                "heritage": None,
                "tarot_card": None,
                "origin": None,
                "beginnings": [],
            },
        )
    return (
        bio_profile.concept,
        bio_profile.quote,
        {
            "family": bio_profile.family,
            "heritage": _id_name_or_null(bio_profile.heritage),
            "tarot_card": _id_name_or_null(bio_profile.tarot_card),
            # #3898 — the Beginnings the character holds, which is what the sheet means
            # by "Beginning" (Caretaker, Sleeper, Misbegotten). Distinct from `origin`
            # below, which is the realm they are FROM. A set that only grows (#3775), so
            # this is a list, and a cover profile presents its own fabricated set.
            "beginnings": [
                IdNameRef(id=row.pk, name=row.name) for row in bio_profile.beginnings.all()
            ],
            "origin": _id_name_or_null(bio_profile.origin_realm),
        },
    )


def compose_fullname(key: str, family_name: str) -> str:
    """The real full name: "FirstName FamilyName", the family's name said once (#5206).

    A character made by character creation is already keyed "FirstName FamilyName"
    (``_build_character_full_name``), so the family's name is added only to a key that does
    not already end with it (a staff-made "Alaric" in house Valardin reads "Alaric Valardin").
    The waiting sheet composes its name the same way.
    """
    if not family_name or key == family_name or key.endswith(f" {family_name}"):
        return key
    return f"{key} {family_name}"


def _resolve_identity_reveal(
    character: ObjectDB,
    family: Any,
    name: str,
    reveal_identity: bool,
    sheet: CharacterSheet,
) -> tuple[str, IdNameRef | None]:
    if not reveal_identity:
        # The presented (mask/cover) name is already resolved; never compose the real db_key
        # with a family name here, and withhold the real progression path.
        return name, None
    fullname = compose_fullname(character.db_key, family.name if family is not None else "")
    # Latest path from prefetched path_history (ordered by -selected_at).
    path_history: list = sheet.cached_path_history
    path_value = _id_name(path_history[0].path) if path_history else None
    return fullname, path_value


def _resolve_worship(
    sheet: CharacterSheet, privileged: bool
) -> tuple[IdNameRef | None, bool | None]:
    # Public worship only (#2355) — the secret side never leaves owner surfaces.
    # The heart-vs-lip-service inward truth (#2361) is privileged-only, same
    # leak-table pattern as current_mood below — the public record shows only
    # the public act (Ratified amendment #2).
    worship_sincere: bool | None = None
    try:
        declaration = sheet.worship_declaration
        worship = _id_name_or_null(declaration.public_being)
        if privileged:
            worship_sincere = declaration.public_is_sincere
    except ObjectDoesNotExist:
        worship = None
    return worship, worship_sincere


def _resolve_birthday(sheet: CharacterSheet) -> str | None:
    # Celebrated birthday is public sheet data (#2756); the true age axes are
    # owner/staff-only per the leak table (chronological stays None for a
    # Sleeper even when privileged — unknowable, rendered "Unknown").
    if sheet.birthday_month is not None and sheet.birthday_day is not None:
        return format_ic_month_day(sheet.birthday_month, sheet.birthday_day)
    return None


def _resolve_vacancy(sheet: CharacterSheet, *, privileged: bool) -> VacancyRef | None:
    """The held vacancy from the primary persona's active membership (#3648).

    ``importance`` (the family's real reckoning) is withheld from a
    non-privileged viewer, mirroring the age-axes leak-table pattern;
    ``presumed_importance`` (what outsiders assume) always shows.

    Reads ``cached_vacancy_memberships`` (the nested Prefetch inside
    ``_PERSONAS_PREFETCH_RELATED``'s own ``personas`` queryset) off each of the
    sheet's prefetched personas when the viewset queryset ran - zero extra
    queries. ``cached_vacancy_memberships`` is always set alongside
    ``cached_personas`` (same Prefetch, same query), so once the latter is
    present the former is guaranteed too. A nested or non-viewset caller that
    built its own sheet without that prefetch (``cached_personas`` absent)
    falls back to the direct query below.
    """
    if hasattr(sheet, "cached_personas"):
        memberships = [
            membership
            for persona in sheet.cached_personas
            for membership in persona.cached_vacancy_memberships
        ]
        membership = memberships[0] if memberships else None
    else:
        membership = (
            OrganizationMembership.objects.filter(
                persona__character_sheet=sheet, vacancy__isnull=False, left_at__isnull=True
            )
            .select_related("vacancy")
            .first()
        )
    if membership is None:
        return None
    vacancy = membership.vacancy
    return VacancyRef(
        name=vacancy.name,
        presumed_importance=vacancy.presumed_importance,
        importance=vacancy.importance if privileged else None,
    )


def _build_identity(
    sheet: CharacterSheet,
    *,
    display_name: str | None = None,
    reveal_identity: bool = True,
    bio_profile: Profile | None = None,
    privileged: bool = False,
) -> IdentitySection:
    """Build the identity section (#1109/#1270-aware).

    ``display_name`` is the name resolved for the viewer (the presented persona / sdesc / reveal);
    defaults to the character's key. ``bio_profile`` is the **presented face's** bio (#1270): the
    real ``true_profile`` for a revealed identity, a cover persona's own (fabricated) profile when
    presenting an anonymous face that has authored one, or None (concept/quote blank). When
    ``reveal_identity`` is False — a non-privileged viewer of an anonymous face — the **real
    fullname** and **path** are withheld, but the presented face's own concept/quote AND lineage
    (#1270 slice 3: a cover persona's *fabricated* family/heritage/tarot/origin) DO show, so a
    cover identity reads as a real person. A non-revealed face with no cover profile shows none.

    Age, gender, species, pronouns and birthday are the character's own. A viewer who does not
    read the real character gets them replaced by ``_with_face_claims`` (#5403).
    """
    character = sheet.character
    name = display_name if display_name is not None else character.db_key
    concept, quote, lineage = _presented_bio_fields(bio_profile)
    family = lineage["family"]

    pronouns = PronounsData(
        subject=sheet.pronoun_subject,
        object=sheet.pronoun_object,
        possessive=sheet.pronoun_possessive,
    )

    fullname, path_value = _resolve_identity_reveal(character, family, name, reveal_identity, sheet)
    worship, worship_sincere = _resolve_worship(sheet, privileged)
    birthday = _resolve_birthday(sheet)

    return IdentitySection(
        name=name,
        fullname=fullname,
        concept=concept,
        quote=quote,
        age=sheet.apparent_age,
        birthday=birthday,
        chronological_age=sheet.chronological_age if privileged else None,
        biological_age=sheet.biological_age if privileged else None,
        withered_years=sheet.withered_years if privileged else None,
        gender=_id_name_or_null(sheet.gender, name_field="display_name"),
        pronouns=pronouns,
        species=_id_name_or_null(sheet.species),
        heritage=lineage["heritage"],
        beginnings=lineage["beginnings"],
        family=_id_name_or_null(family),
        tarot_card=lineage["tarot_card"],
        origin=lineage["origin"],
        path=path_value,
        worship=worship,
        worship_sincere=worship_sincere,
        # #2994 — INTERNAL; owner/staff only, mirrors the age-axes leak-table pattern.
        current_mood=_id_name_or_null(sheet.current_mood) if privileged else None,
        vacancy=_resolve_vacancy(sheet, privileged=privileged),
    )


def _with_face_claims(identity: IdentitySection, claims: FaceClaims) -> IdentitySection:
    """``identity`` as a viewer who does not read the real character gets it (#5403).

    Age, gender, species and pronouns are what the face claims, None when unfilled. A face
    claims no birthday, so none is sent.
    """
    identity["age"] = claims.age
    identity["birthday"] = None
    identity["gender"] = _id_name_or_null(claims.gender, name_field="display_name")
    identity["species"] = _id_name_or_null(claims.species)
    identity["pronouns"] = PronounsData(
        subject=claims.pronouns.subject,
        object=claims.pronouns.object,
        possessive=claims.pronouns.possessive,
    )
    return identity


_APPEARANCE_SELECT_RELATED: tuple[str, ...] = ("build",)
_APPEARANCE_PREFETCH_RELATED: tuple[str | Prefetch, ...] = (
    "form_state__active_form",
    "form_state__active_fake_overlay",
)


def _resolve_active_persona(sheet: CharacterSheet) -> Persona | None:
    """The presented face, resolved from prefetched ``cached_personas`` (0 queries, unless
    the worn face was made after the list was read: then the list is read again).

    Mirrors ``scenes.services.active_persona_for_sheet`` (the ``active_persona`` FK,
    else the PRIMARY persona) but reads the prefetch so the builder stays query-free.
    """
    personas: list[Persona] = sheet.cached_personas
    active_id = sheet.active_persona_id
    if active_id is None:
        return next((p for p in personas if p.persona_type == PersonaType.PRIMARY), None)
    worn = next((p for p in personas if p.pk == active_id), None)
    if worn is None:
        # The list is a ``to_attr`` prefetch kept on the shared sheet instance, and Django
        # does not run one again while the attribute is there (ADR-0263). A face made since
        # the list was read is missing from it, and reading "the worn face is not in the
        # list" as "no face" showed the real character behind a new alternate identity
        # (#5381). Read the list again, once, and look for the worn face in it.
        sheet.__dict__.pop("cached_personas", None)
        prefetch_related_objects([sheet], *_PERSONAS_PREFETCH_RELATED)
        worn = next((p for p in sheet.cached_personas if p.pk == active_id), None)
    return worn


def _presented_bio_profile(
    sheet: CharacterSheet, active: Persona | None, *, reveal_identity: bool
) -> Profile | None:
    """The bio (concept/quote/story) source for the presented face (#1270).

    - **Revealed** (owner/staff/primary-public/discovered) → the real ``true_profile``.
    - **Anonymous face with its own authored cover profile** → that cover profile (a fabricated
      bio shown as if real, so the cover doesn't out itself with an empty one).
    - **Anonymous face with no cover profile** → None (concept/quote/story blank). Never the real
      ``true_profile`` for a non-revealed face — that would de-anonymize.
    """
    if reveal_identity:
        return sheet.true_profile
    if (
        active is not None
        and active.profile_id is not None
        and active.profile_id != sheet.true_profile_id
    ):
        return active.profile
    return None


def _viewer_is_privileged(sheet: CharacterSheet, user: Any) -> bool:
    """Staff, or the viewer's account currently plays this character (#1109).

    Query-free: reads the prefetched ``cached_tenures`` (via ``current_tenure``).
    """
    if user is None or not user.is_authenticated:
        return False
    if user.is_staff:
        return True
    roster_entry = sheet.roster_entry
    if roster_entry is None:
        return False
    current = roster_entry.current_tenure
    return current is not None and current.player_data.account_id == user.pk


def _kit_disguise_worn(sheet: CharacterSheet) -> bool:
    """Whether a kit disguise lies over the character's face (a prefetched read, no query)."""
    form_state = sheet.form_state_or_none
    return form_state is not None and form_state.active_fake_overlay_id is not None


def _presents_a_mask(sheet: CharacterSheet, active: Persona | None) -> bool:
    """Whether the character is masked now (#5403): a non-primary face or a kit disguise.

    The one answer to "is this sheet read through a mask". It reads the same state as the
    appearance resolver (``_read_face``, ``_reads_true_character``), so the permissions and
    the body can never disagree about whether Alice is masked.
    """
    return (
        active is not None and active.persona_type != PersonaType.PRIMARY
    ) or _kit_disguise_worn(sheet)


def _viewer_access_level(
    sheet: CharacterSheet, request: Request | None, privileged: bool, *, masked: bool = False
) -> int:
    """The viewer's section-visibility openness (#1271): 2=SELF, 1=FRIENDS, 0=PUBLIC.

    Privileged (owner/staff) see everything, and cost nothing: they return above the
    check. While the character is ``masked`` (#5403), everyone else is below every tier
    (``SHEET_ACCESS_MASKED``): what she normally shows friends or everyone would give her
    away, so it is hidden from others until the mask comes off. A masked sheet pays no
    friends-list read. For everyone else the FRIENDS check (is the viewer's face on the sheet
    owner's friends list) runs at most once, and only when some section is
    actually gated to FRIENDS.

    That short-circuit used to spare the all-default sheet entirely. It no longer does,
    and the change is deliberate: since #3906 the default sheet HAS a FRIENDS-gated
    section (``standing_visibility``), so a non-privileged viewer now always pays one
    indexed ``exists()``. That is the price of the ruling — standing is friends-by-
    default, so the friends list is the answer and has to be read. Do not "restore" the
    saving by narrowing the tier list again; that is #3923.

    The tiers come from ``CharacterSheet.visibility_field_names()`` rather than a list
    written out here. #3923: this function used to carry its own copy of four field
    names, #3906 added ``standing_visibility`` without updating it, and the
    short-circuit below then returned PUBLIC for a sheet whose only FRIENDS-gated
    section was the new one — so every friend was resolved as a stranger and standing
    was withheld from exactly the people it had just been opened to. That omission
    fails OPEN and raises nothing, which is why the list must not be duplicated.
    """
    if privileged:
        return 2
    if masked:
        return SHEET_ACCESS_MASKED
    if request is None or not request.user.is_authenticated:
        return 0
    gated = tuple(getattr(sheet, field_name) for field_name in sheet.visibility_field_names())
    if SheetVisibility.FRIENDS not in gated:
        return 0  # nothing is FRIENDS-gated → no need to resolve the friends list
    return 1 if _viewer_is_friend(sheet, request) else 0


def _viewer_is_friend(sheet: CharacterSheet, request: Request | None) -> bool:
    """Has this character's current player friended the face the viewer is showing (#5403)?

    The FRIENDS test for both the section tiers above and the Gallery's NSFW veil
    (#4151: a friend sees every picture plain, a stranger sees NSFW ones veiled). The viewer
    is the character they are on, under the face it wears now.
    """
    from world.relationships.reads import resolve_viewer_sheet  # noqa: PLC0415
    from world.scenes.friend_services import is_friend  # noqa: PLC0415

    if request is None or not request.user.is_authenticated:
        return False
    roster_entry = sheet.roster_entry
    current = roster_entry.current_tenure if roster_entry is not None else None
    if current is None:
        return False
    viewer = resolve_viewer_sheet(request)
    viewer_entry = viewer.roster_entry_or_none if viewer is not None else None
    viewer_tenure = viewer_entry.current_tenure if viewer_entry is not None else None
    if viewer_tenure is None:
        return False
    return is_friend(owner_tenure=current, friend_tenure=viewer_tenure)


def _section_visible(access: int, visibility: str) -> bool:
    """Whether a viewer at ``access`` openness may see a section with this tier (#1271)."""
    return access >= SHEET_VISIBILITY_RANK[visibility]


def _resolve_presented_identity(
    sheet: CharacterSheet,
    active: Persona | None,
    user: Any,
    privileged: bool,
    viewer_sheet: CharacterSheet | None,
) -> tuple[str, bool]:
    """``(display_name, reveal_identity)`` for the presented face, per viewer (#1109).

    ``reveal_identity`` gates the character's real name / bio. It is shown to the owner / staff,
    for the PRIMARY public face, and to a viewer who has discovered an anonymous face's link. A
    named alt (hidden link) or an undiscovered mask keeps the character's primary identity hidden.
    The discovery lookup happens only in the anonymous-and-non-privileged branch (one query).
    The reveal rule itself is ``identity_revealed_to_viewer``, shared with ``look`` (#4030), and
    its viewer is ``viewer_sheet``, the one character the caller is on (#4413).
    """
    if active is None:
        return sheet.character.db_key, True
    if privileged:
        # The owner / staff always know who this is; when they're looking at a non-primary
        # face, append the real (primary) identity in parens so it's never ambiguous which
        # character a presented alt or mask belongs to — the same reason a GM needs it.
        if active.persona_type != PersonaType.PRIMARY:
            primary = next(
                (p for p in sheet.cached_personas if p.persona_type == PersonaType.PRIMARY), None
            )
            if primary is not None and primary.pk != active.pk:
                return f"{active.name} ({primary.name})", True
        return active.name, True
    from world.scenes.persona_display import identity_revealed_to_viewer  # noqa: PLC0415

    if not active.is_fake_name:
        # Named face: render its own name; reveal the character bio only for the PRIMARY (the
        # main public identity). A named ESTABLISHED alt keeps its link to the primary hidden.
        return active.name, identity_revealed_to_viewer(active, viewer_sheet=None)

    from world.scenes.persona_display import resolve_display_for_viewer  # noqa: PLC0415

    return resolve_display_for_viewer(
        active, viewer_sheet=viewer_sheet, is_staff=bool(user and user.is_staff)
    )


def _reads_true_character(
    sheet: CharacterSheet, *, reveal_identity: bool, privileged: bool
) -> bool:
    """The owner, staff, or a viewer who knows who this is and sees no kit disguise (#5403)."""
    return privileged or (reveal_identity and not _kit_disguise_worn(sheet))


def _read_face(
    sheet: CharacterSheet, active: Persona | None, *, reveal_identity: bool, privileged: bool
) -> FaceReading:
    """The body this viewer reads, from the one appearance resolver (#5403).

    The owner and staff read the real body. So does a viewer who has seen through a mask
    that has no kit disguise over it. Everyone else reads what the face shows.
    """
    seen_through = (
        _reads_true_character(sheet, reveal_identity=reveal_identity, privileged=privileged)
        and active is not None
        and active.persona_type != PersonaType.PRIMARY
    )
    if privileged or seen_through:
        # Knowing who is under a mask does not see through clothing.
        return real_reading(sheet, through_clothing=privileged)
    return shown_reading(sheet, persona=active)


def _build_appearance(
    sheet: CharacterSheet,
    *,
    reveal_identity: bool,
    privileged: bool,
    reading: FaceReading | None = None,
) -> AppearanceSection:
    """Build the appearance section. The traits and height band are the one resolver's (#5403).

    Identity gating (#1325):

    - **Exact ``height_inches`` is owner/staff-only** (``privileged``). Every other
      observer — including a stranger viewing the real public face — sees ``None`` and
      reads only the coarse ``height_band`` (you can tell someone is tall by looking, but
      not their precise inches, and two faces of one character can't be matched on it).
      A face reads its own claimed band, or none.
    - **``build`` is the real one**, so a viewer who has not seen through a mask or a kit
      disguise reads none (#5403).
    - **Free-text ``description`` shows only when ``reveal_identity``.** A mask must not
      leak prose that names height, scars, or hair ("a tall auburn-haired woman…"); a viewer
      who has not seen through it reads the mask's own description instead (#4033). A kit
      disguise over the primary face withholds it from all but the owner and staff (#5403).

    Reads prefetched form state and personas. Descriptor rows are read fresh by the
    resolver: a list cached on the identity-mapped persona would miss a later row.
    ``reading`` is this viewer's ``_read_face``, passed in when the caller already has it.
    """
    active = _resolve_active_persona(sheet)
    if reading is None:
        reading = _read_face(sheet, active, reveal_identity=reveal_identity, privileged=privileged)
    true_character = _reads_true_character(
        sheet, reveal_identity=reveal_identity, privileged=privileged
    )
    band = reading.claims.height_band

    return AppearanceSection(
        height_inches=sheet.true_height_inches if privileged else None,
        height_band=band.display_name if band is not None else None,
        build=(
            _id_name_or_null(sheet.build, name_field="display_name") if true_character else None
        ),
        description=(
            sheet.additional_desc
            if reveal_identity and (privileged or not kit_hides_written_description(sheet))
            else mask_description(active)
        ),
        form_traits=[
            FormTraitEntry(trait=t.trait_display, value=t.display) for t in reading.traits
        ],
        striking_features=_build_striking_features(
            sheet, reveal_identity=reveal_identity, privileged=privileged
        ),
        unknown_lines=[
            UnknownLineEntry(key=line.key, label=line.label, value=line.value)
            for line in unknown_box_lines(reading)
        ],
    )


def _build_striking_features(
    sheet: CharacterSheet, *, reveal_identity: bool, privileged: bool
) -> list[StrikingFeatureEntry]:
    """The Physical page's "Striking features" block (#5283): one line per feature.

    Read from the modifiers whose source names a feature (``striking_features``, one
    query). The features are the real body's, so the block is empty for a viewer who
    is shown a mask (``reveal_identity`` false) or a disguise overlay, the way the
    free-text description and the real form's traits are withheld there. Anyone but
    the owner and staff reads only what shows: a marking under clothing is left out.
    """
    if not privileged and (not reveal_identity or _kit_disguise_worn(sheet)):
        return []
    return [
        StrikingFeatureEntry(feature=line.feature, qualities=line.qualities)
        for line in striking_features(sheet, visible_only=not privileged)
    ]


_STATS_SELECT_RELATED: tuple[str, ...] = ()
_STATS_PREFETCH_RELATED: tuple[str | Prefetch, ...] = (
    Prefetch(
        "trait_values",
        queryset=CharacterTraitValue.objects.filter(
            trait__trait_type=TraitType.STAT
        ).select_related("trait"),
        to_attr="cached_trait_values",
    ),
)


def _build_stats(sheet: CharacterSheet) -> dict[str, int]:
    """Build the stats section: a flat dict mapping stat name to its value.

    Every trait shows its stored value (#5091, ADR-5091): a stat of 20 reads 20. The
    queryset is pre-filtered to stat-type traits via Prefetch in the viewset.
    """
    return {tv.trait.name: tv.value for tv in sheet.cached_trait_values}


def _build_buffed_stats(sheet: CharacterSheet) -> dict[str, int]:
    """The stats whose buffed value differs from the stored one: stat name to buffed value.

    The value is the one a check, carrying capacity and fatigue read (#4730): the stored
    value plus the modifier ``TraitHandler.get_trait_modifier`` gives it, on the same
    stored scale as ``stats`` (#5091). A stat nothing changes is left out, so the client
    shows one number for it. Modifiers come from one bounded pass over the whole stat list
    (``trait_modifiers_for_sheet``), never a read per stat.
    """
    from world.mechanics.services import trait_modifiers_for_sheet  # noqa: PLC0415

    modifiers = trait_modifiers_for_sheet(sheet, [tv.trait for tv in sheet.cached_trait_values])
    return {
        tv.trait.name: tv.value + modifiers[tv.trait.pk]
        for tv in sheet.cached_trait_values
        if modifiers.get(tv.trait.pk, 0) != 0
    }


def _build_bonuses(sheet: CharacterSheet, *, privileged: bool) -> list[BonusGroupEntry]:
    """The Bonuses band (#5206): each bonus total by kind, with the sources that gave it.

    Built only when the stats section shows (the caller gates it on ``show_stats``). A
    secret card's source line reaches only a privileged viewer (the owner, staff), the way
    ``_build_distinctions`` lists the card itself; its value still counts in the total.
    """
    from world.mechanics.bonuses import bonus_groups_for_sheet  # noqa: PLC0415

    return bonus_group_entries(bonus_groups_for_sheet(sheet, privileged=privileged))


def bonus_group_entries(groups: Iterable[BonusGroup]) -> list[BonusGroupEntry]:
    """The band's groups as the payload's typed entries; the in-game sheet and the
    character-creation waiting sheet both shape them here (#5206)."""
    return [
        BonusGroupEntry(
            category=group.category_name,
            heading=group.heading,
            rows=[
                BonusRowEntry(
                    target=row.target_name,
                    label=row.label,
                    definition=row.definition,
                    total=row.total,
                    immune=row.immune,
                    reads_as=row.reads_as,
                    sources=[
                        BonusSourceEntry(label=source.label, value=source.value)
                        for source in row.sources
                    ],
                )
                for row in group.rows
            ],
        )
        for group in groups
    ]


def _build_stat_sections(sheet: CharacterSheet, *, show: bool) -> dict[str, dict[str, int]]:
    """The payload's ``stats`` and ``buffed_stats``, empty when stats are hidden."""
    if not show:
        return {"stats": {}, "buffed_stats": {}}
    return {"stats": _build_stats(sheet), "buffed_stats": _build_buffed_stats(sheet)}


_SKILLS_SELECT_RELATED: tuple[str, ...] = ()
_SKILLS_PREFETCH_RELATED: tuple[str | Prefetch, ...] = (
    # A skill's rating is its trait's CharacterTraitValue (#5010); a skill is a
    # skill-type trait (#5008).
    Prefetch(
        "trait_values",
        queryset=CharacterTraitValue.objects.filter(
            trait__trait_type=TraitType.SKILL
        ).select_related("trait"),
        to_attr="cached_skill_values",
    ),
    Prefetch(
        "specialization_values",
        queryset=CharacterSpecializationValue.objects.select_related("specialization"),
        to_attr="cached_specialization_values",
    ),
)


def _build_skills(sheet: CharacterSheet) -> list[SkillEntry]:
    """Build the skills section: a list of skill entries with nested specializations.

    A skill's ``value`` is the number a roll uses, the stored rating plus the modifier
    its distinctions, equipment and conditions give it (#4820), read through
    ``trait_modifiers_for_sheet`` in a bounded pass; the XP gate reads the stored rating.
    """
    from world.mechanics.services import trait_modifiers_for_sheet  # noqa: PLC0415

    # Build a lookup of specialization values keyed by parent_skill_id
    spec_by_skill: dict[int, list[SpecializationEntry]] = {}
    for sv in sheet.cached_specialization_values:
        skill_id = sv.specialization.parent_skill_id
        spec_by_skill.setdefault(skill_id, []).append(
            SpecializationEntry(
                id=sv.specialization.pk, name=sv.specialization.name, value=sv.value
            )
        )

    modifiers = trait_modifiers_for_sheet(sheet, [tv.trait for tv in sheet.cached_skill_values])
    result: list[SkillEntry] = []
    for csv in sheet.cached_skill_values:
        skill = csv.trait
        modifier = modifiers.get(skill.pk, 0)
        result.append(
            SkillEntry(
                skill=SkillRef(id=skill.pk, name=skill.name, category=skill.category),
                value=csv.value + modifier,
                modifier=modifier,
                at_boundary=is_skill_at_xp_boundary(csv.value),
                specializations=spec_by_skill.get(skill.pk, []),
            )
        )
    return result


_PATH_DETAIL_SELECT_RELATED: tuple[str, ...] = ()
_PATH_DETAIL_PREFETCH_RELATED: tuple[str | Prefetch, ...] = (_SHARED_PATH_HISTORY_PREFETCH,)


def _build_path_detail(sheet: CharacterSheet) -> PathDetailSection | None:
    """Build the detailed path section with step, tier, and history.

    Returns ``None`` when no path history exists for the character.  The
    ``path_history`` queryset is expected to be prefetched and ordered by
    ``-selected_at`` (newest first) so that index 0 is the current path.
    """
    path_history: list = sheet.cached_path_history
    if not path_history:
        return None

    current = path_history[0]
    current_path = current.path

    history_list: list[PathHistoryEntry] = [
        PathHistoryEntry(
            path=entry.path.name,
            stage=entry.path.stage,
            tier=PathStage(entry.path.stage).label,
            date=entry.selected_at.date().isoformat(),
        )
        for entry in path_history
    ]

    return PathDetailSection(
        id=current_path.pk,
        name=current_path.name,
        stage=current_path.stage,
        tier=PathStage(current_path.stage).label,
        history=history_list,
    )


_DISTINCTIONS_SELECT_RELATED: tuple[str, ...] = ()
_DISTINCTIONS_PREFETCH_RELATED: tuple[str | Prefetch, ...] = (
    Prefetch(
        "distinctions",
        queryset=CharacterDistinction.objects.select_related("distinction"),
        to_attr="cached_distinctions",
    ),
)


def _build_distinctions(sheet: CharacterSheet, *, privileged: bool) -> list[DistinctionEntry]:
    """Build the distinctions section: the character's *public* distinctions (#1334).

    Sensitive distinctions are *relocated* into Secrets (criminal / scandalous kinds, or a
    player-gated one): they drop off this public list and surface on the secret tab once learned.
    A non-privileged viewer sees only the non-secret entries; the owner / staff see all, with
    ``is_secret`` flagging which are gated and ``is_cover`` which stand in for one (a stranger
    reads a cover as any held card). Listed by ``held_distinction_sort_key`` (name), the
    order the waiting sheet lists them in too. Expects ``sheet.distinctions``
    prefetched with ``select_related("distinction")`` so the secret state resolves query-free.
    """
    return [
        DistinctionEntry(
            id=cd.pk,
            name=cd.distinction.name,
            rank=cd.rank,
            notes=cd.notes,
            is_secret=cd.is_secret,
            is_from_glimpse=cd.from_glimpse_id is not None,
            # The cover flag names the secret it stands in for (#4875 review): a stranger
            # reads the cover as a held card and nothing more.
            is_cover=privileged and cd.is_cover,
        )
        for cd in sorted(
            sheet.cached_distinctions,
            key=lambda cd: held_distinction_sort_key(cd.distinction.name),
        )
        if privileged or not cd.is_secret
    ]


_MAGIC_SELECT_RELATED: tuple[str, ...] = ("aura",)
_MAGIC_PREFETCH_RELATED: tuple[str | Prefetch, ...] = (
    # Style is caster-derived (#2700) — the magic section reads the current path's style.
    _SHARED_PATH_HISTORY_PREFETCH,
    Prefetch(
        "character_gifts",
        queryset=CharacterGift.objects.select_related("gift").prefetch_related(
            Prefetch("gift__resonances", to_attr="cached_resonances")
        ),
        to_attr="cached_character_gifts",
    ),
    Prefetch(
        "character_techniques",
        # effect_type is select_related for the serializer's own display of it;
        # is_technique_hostile stopped reading its base_power in #3682 (ADR-0278).
        # technique_payload_prefetches() lands every payload table on the
        # cached_property name summarize_technique_effects reads, so building the
        # effect summary for the whole spellbook stays inside this section's
        # zero-extra-query guarantee (#2898). It is shared with the cast list so
        # the two cannot drift apart on which tables they cover (#3682).
        queryset=CharacterTechnique.objects.select_related(
            "technique__gift",
            "technique__effect_type",
            # #4099: the hold's own name/description/price — ride this prefetch
            # rather than a second query per technique.
            "price",
            "price__inflicted_condition",
            "early_form",
            "early_form__resonance",
        ).prefetch_related(
            *technique_payload_prefetches(prefix="technique__"),
            # #2901: the per-caster form list walks the technique's variants.
            # select_related("resonance") because each form is labelled by the
            # resonance a player passes to `cast ... variant=<resonance>`; the
            # variants' own payload rows are NOT prefetched here because each
            # form's summary is cached on its TechniqueVariant row and so is
            # built once per variant for the whole process, not per sheet read.
            Prefetch(
                "technique__variants",
                queryset=TechniqueVariant.objects.select_related("resonance"),
                to_attr="cached_variants",
            ),
        ),
        to_attr="cached_character_techniques",
    ),
    Prefetch(
        "motif__resonances",
        queryset=MotifResonance.objects.select_related("resonance").prefetch_related(
            Prefetch(
                "facet_assignments",
                queryset=MotifResonanceAssociation.objects.select_related("facet"),
                to_attr="cached_facet_assignments",
            ),
            Prefetch(
                "style_assignments",
                queryset=MotifResonanceStyle.objects.select_related("style"),
                to_attr="cached_style_assignments",
            ),
        ),
        to_attr="cached_resonances",
    ),
    Prefetch(
        "aura__glimpse_tags",
        queryset=CharacterGlimpseTag.objects.select_related("tag"),
        to_attr="cached_glimpse_tags",
    ),
    aura_shares_prefetch("aura__"),
)


def _build_magic_gifts(sheet: CharacterSheet) -> list[GiftEntry]:
    """Build the gifts sub-section of magic from prefetched CharacterGift data.

    Groups character techniques by gift and includes gift resonances.
    """
    # Style is caster-derived (#2700): every technique this character knows is worked
    # in their own path's style, so it is resolved once here rather than per technique.
    # Read from the already-prefetched path history (ordered -selected_at) rather than
    # re-querying — this section is covered by a zero-extra-query guarantee.
    path_history: list = sheet.cached_path_history
    current_path = path_history[0].path if path_history else None
    style_name = (
        current_path.style.name
        if current_path is not None and current_path.style_id is not None
        else ""
    )

    # Build a lookup of techniques by gift_id from prefetched character_techniques
    character = sheet.character
    # #4099, #4458: the next perk each TECHNIQUE thread will reach, and the active perks it
    # holds now. A fixed number of queries for the whole sheet (none when the character
    # holds no technique at all, and none for perks when no technique thread is live) —
    # never per technique.
    next_perks = next_perks_by_technique(character) if sheet.cached_character_techniques else {}
    held_perks = technique_perks_by_technique(sheet) if sheet.cached_character_techniques else {}
    # #4099: what each held price consumes per paid cast. One fixed query for the
    # whole sheet, none when no hold carries a price.
    price_components = price_components_by_price(
        ct.price_id for ct in sheet.cached_character_techniques if ct.price_id is not None
    )
    techniques_by_gift: dict[int, list[TechniqueEntry]] = {}
    for ct in sheet.cached_character_techniques:
        tech = ct.technique
        techniques_by_gift.setdefault(tech.gift_id, []).append(
            TechniqueEntry(
                name=hold_display_name(ct, fallback=tech.name),
                catalog_name=tech.name,
                level=tech.level,
                style=style_name,
                description=ct.custom_description or tech.description,
                # Cached on the Technique row, so the whole spellbook costs one
                # build per distinct technique however many characters read it (#2898).
                effect_summary=tech.cached_effect_summary,
                # Which forms of it this caster can work (#2901). Reads the
                # prefetched variants + the cached threads handler, and each
                # form's own summary is cached on its TechniqueVariant row, so
                # this adds no query per technique.
                forms=available_technique_forms(
                    character, tech, character_technique=ct, sheet=sheet
                ),
                perks=held_perks.get(tech.pk, []),
                # #4099: the hold's own price and next perk — ride the
                # already-prefetched hold and the one fixed catalog query above.
                price=technique_price_payload(ct, components=price_components),
                next_perk=next_perks.get(tech.pk),
            )
        )

    gifts: list[GiftEntry] = []
    for cg in sheet.cached_character_gifts:
        gift = cg.gift
        resonance_names = [r.name for r in gift.cached_resonances]
        gifts.append(
            GiftEntry(
                name=gift.name,
                description=gift.description,
                resonances=resonance_names,
                techniques=techniques_by_gift.get(gift.pk, []),
            )
        )
    return gifts


def _build_magic_motif(sheet: CharacterSheet) -> MotifSection | None:
    """Build the motif sub-section from the character's Motif (OneToOne).

    Returns ``None`` when the character has no motif.
    """
    try:
        motif = sheet.motif
    except Motif.DoesNotExist:
        return None

    resonances: list[MotifResonanceEntry] = []
    for mr in motif.cached_resonances:
        facet_names = [fa.facet.name for fa in mr.cached_facet_assignments]
        style_names = [sa.style.name for sa in mr.cached_style_assignments]
        resonances.append(
            MotifResonanceEntry(name=mr.resonance.name, facets=facet_names, styles=style_names)
        )

    return MotifSection(description=motif.description, resonances=resonances)


def magic_check_section(path: Path | None) -> MagicCheckSection | None:
    """What a character on ``path`` rolls for her magic check, or None with no Path.

    The Path's stats in name order (``Path.cached_stats``) and the active skill of the
    Path's casting style (#5394). A Path whose stat staff have not set yet lists none,
    and a Path whose style names no active skill reads None for the skill; the roll
    then goes without that term. The waiting sheet builds the same entry from the
    draft's Path (``world.character_creation.sheet_preview``).
    """
    if path is None:
        return None
    return MagicCheckSection(
        stats=[_id_name(stat) for stat in path.cached_stats],
        skill=_id_name_or_null(path_magic_skill(path)),
    )


def _build_magic_check(sheet: CharacterSheet) -> MagicCheckSection | None:
    """The magic check sub-section, from the character's current Path.

    Read from the already-prefetched path history (ordered -selected_at), as
    ``_build_magic_gifts`` reads the style.
    """
    path_history: list = sheet.cached_path_history
    return magic_check_section(path_history[0].path if path_history else None)


def _build_magic_anima_ritual(sheet: CharacterSheet) -> AnimaRitualSection | None:
    """Build the anima ritual sub-section from the character's own SCENE_ACTION Ritual.

    The ritual is the character's, not her account's (#5280): it is the one her roster entry
    has a ``CharacterRitualKnowledge`` row for, read with ``character_scene_action_rituals``.
    It is one query per sheet read and deliberately not a ``Prefetch(to_attr=)`` onto the
    roster entry: that entry is identity-mapped, so a list set on it outlives the request
    and would hide a ritual created later. Returns ``None`` when the character knows no
    anima ritual.
    """
    from world.magic.services.anima import character_scene_action_rituals  # noqa: PLC0415

    ritual = (
        character_scene_action_rituals(sheet.pk)
        .select_related(
            "check_config__stat",
            "check_config__skill",
            "check_config__primal_resonance",
            "check_config__outward_resonance",
        )
        .order_by("pk")
        .first()
    )
    if ritual is None:
        return None
    config = ritual.check_config_or_none
    if config is None:
        return None

    return AnimaRitualSection(
        stat=config.stat.name,
        skill=config.skill.name,
        primal_resonance=config.primal_resonance.name if config.primal_resonance else "",
        outward_resonance=config.outward_resonance.name if config.outward_resonance else "",
        description=ritual.description,
    )


def _aura_share_entries(aura: CharacterAura) -> list[AuraShareEntry]:
    """The aura's shares as display entries, highest percent first (ties: Primal, then pk)."""
    ordered = sorted(aura.cached_shares, key=lambda share: share_lead_key(share, share.percent))
    return [
        AuraShareEntry(
            affinity_id=share.affinity_id,
            affinity_name=share.affinity.name,
            percent=share.percent,
        )
        for share in ordered
    ]


def _aura_dominant_name(aura: CharacterAura) -> str:
    """Name of the dominant affinity, blank for an aura that holds no shares yet."""
    return aura.dominant_affinity.name if aura.cached_shares else ""


def _build_magic_aura(character: ObjectDB, *, privileged: bool) -> AuraData | None:
    """Build the aura sub-section (OneToOne on the sheet, read via the puppet).

    Returns ``None`` when the character has no aura. Glimpse tags share the
    prose's visibility (the whole section is already tier-gated), and so does the
    memory state (#5292), which tells a viewer who can already read the Glimpse that
    there is none to read; only the ``can_finish_glimpse`` affordance is
    privileged-only (#2427).
    """
    try:
        aura = character.aura
    except (CharacterAura.DoesNotExist, CharacterSheet.DoesNotExist):
        return None

    # A PrunedCachedProperty the Prefetch above lands on, cleared by every writer of the
    # rows (#5193); before that the prefetched attribute went stale on the shared aura.
    tag_rows: list[CharacterGlimpseTag] = aura.cached_glimpse_tags
    return AuraData(
        id=aura.pk,
        shares=_aura_share_entries(aura),
        dominant_affinity=_aura_dominant_name(aura),
        glimpse_story=aura.glimpse_story,
        glimpse_state=aura.glimpse_state,
        glimpse_memory=aura.glimpse_memory,
        glimpse_tags=[
            GlimpseTagEntry(
                id=row.tag.pk,
                axis=row.tag.axis,
                name=row.tag.name,
                description=row.tag.description,
            )
            for row in tag_rows
        ],
        # While the player has an axis left to answer or the story to write (#5292);
        # before, the door closed once the story was written, which shut an axis left
        # unanswered away with its card.
        can_finish_glimpse=privileged
        and player_can_finish_glimpse(aura, path_id=_current_path_id(aura.character)),
    )


def _current_path_id(sheet: CharacterSheet) -> int | None:
    """The sheet's current path, from the prefetched history (newest first)."""
    path_history: list = sheet.cached_path_history
    return path_history[0].path_id if path_history else None


def _build_magic_resonances(character: ObjectDB) -> list[ResonanceBalanceEntry]:
    """Build the claimed-resonance balances sub-section (#2032).

    Reads the character's cached ``resonances`` handler (``CharacterResonanceHandler``,
    ``typeclasses.characters.Character.resonances``) rather than issuing a fresh
    query — the same identity-mapped source every other resonance-balance reader
    (thread pulls, imbuing, sanctum) uses. Sorted by name for stable rendering.
    """
    entries = [
        ResonanceBalanceEntry(
            name=cr.resonance.name,
            balance=cr.balance,
            lifetime_earned=cr.lifetime_earned,
        )
        for cr in character.resonances.all()
    ]
    entries.sort(key=lambda entry: entry["name"])
    return entries


def _build_magic_ultimates(sheet: CharacterSheet) -> list[KnownUltimateEntry]:
    """Known ultimates, same visibility as the spellbook (#4098 leak table).

    The owner reads the discovered technique's real name/description (never the raw
    SWORD/SHIELD/CROWN category word) alongside the authored reveal label.

    Deliberately NOT a ``to_attr`` prefetch (#4098 fix round 1): ``choose_ultimate``
    writes a ``KnownUltimate`` row mid-session with no sheet-queryset refetch in
    between, so a prefetch on the idmapper-shared ``CharacterSheet`` would go stale
    across that write (sharedmemory-model skill) — an ultimate picked this Audere
    would never show up on the sheet. One plain query per read instead, ordered to
    match the model's own ``Meta.ordering`` explicitly for a stable render.
    """
    known = list(
        KnownUltimate.objects.filter(character=sheet)
        .select_related("technique")
        .order_by("discovered_at", "pk")
    )
    if not known:
        return []
    from world.magic.audere import AudereThreshold  # noqa: PLC0415

    threshold = AudereThreshold.objects.cached_singleton()
    return [
        KnownUltimateEntry(
            name=row.technique.name,
            description=row.technique.description,
            label=(
                threshold.label_for_category(row.technique.archetype_alignment)
                if threshold is not None
                else ""
            ),
        )
        for row in known
    ]


def _build_magic(sheet: CharacterSheet, *, privileged: bool = False) -> MagicSection | None:
    """Build the magic section with gifts, motif, anima ritual, aura, resonances, ultimates.

    Returns ``None`` when the character has no magic data at all (no gifts,
    no motif, no anima ritual, no aura, no claimed resonances, and no ultimates).
    The magic check entry comes from the Path, which a character with no magic holds
    too, so it does not count as magic data and never opens the section by itself.
    """
    character = sheet.character

    gifts = _build_magic_gifts(sheet)
    motif_data = _build_magic_motif(sheet)
    anima_ritual_data = _build_magic_anima_ritual(sheet)
    aura_data = _build_magic_aura(character, privileged=privileged)
    resonances = _build_magic_resonances(character)
    ultimates = _build_magic_ultimates(sheet)

    # Return None if no magic data exists at all
    if (
        not gifts
        and motif_data is None
        and anima_ritual_data is None
        and aura_data is None
        and not resonances
        and not ultimates
    ):
        return None

    return MagicSection(
        gifts=gifts,
        motif=motif_data,
        magic_check=_build_magic_check(sheet),
        anima_ritual=anima_ritual_data,
        aura=aura_data,
        resonances=resonances,
        ultimates=ultimates,
    )


_STORY_SELECT_RELATED: tuple[str, ...] = ("true_profile",)  # #1270 — background
# The origin rows live behind ``CharacterSheet.origin_slot_rows`` (ADR-0278, #4124),
# cleared by ``CharacterOriginSlot.related_cache_fields``; no to-attr prefetch.
_STORY_PREFETCH_RELATED: tuple[str | Prefetch, ...] = ()


def _build_story(
    *, sheet: CharacterSheet, bio_profile: Profile | None = None, privileged: bool = False
) -> StorySection:
    """Build the story section from the presented face's bio profile (#1270).

    ``bio_profile`` is the real ``true_profile`` for a revealed identity, a cover persona's own
    (fabricated) profile when presenting one, or None (empty story) — so a cover shows its own
    story and a bare anonymous figure shows nothing.

    ``privileged`` gates ``figure_name`` (#3660): a named figure is the owner/staff's business,
    never a foreign viewer's; a stranger sees the tie's kind/tag/group but not the name.
    """
    if bio_profile is None:
        return StorySection(
            background="",
            origin_story_state=sheet.origin_story_state,
            origin_slots=[],
        )
    # Origin-story slot answers are always the real sheet's (#2478) — a cover
    # identity doesn't get its own origin story. Beat rows (#4124) are not here:
    # they are the private sheet's, built by ``_build_beats``.
    raw_slots = [row for row in sheet.origin_slot_rows if row.slot_id is not None]
    origin_slots = [
        OriginSlotEntry(
            slot_id=row.slot_id,
            slot_name=row.slot.name,
            slot_prompt=row.slot.prompt,
            value=row.value,
            kind=row.slot.kind,
            connection_kind=row.slot.connection_kind,
            life_stage=row.slot.life_stage,
            choice_name=row.choice.name if row.choice_id else "",
            choice_description=row.choice.description if row.choice_id else "",
            organization_id=row.organization_id,
            organization_name=row.organization.name if row.organization_id else "",
            figure_name=row.figure_name if privileged else "",
        )
        for row in raw_slots
    ]
    return StorySection(
        background=bio_profile.background,
        origin_story_state=sheet.origin_story_state,
        origin_slots=origin_slots,
    )


# The goals are a cached handler on the sheet (``CharacterSheet.goal_rows``, ADR-0278),
# cleared by a goal's own save or delete, so nothing is prefetched here: a
# ``Prefetch(to_attr=...)`` onto the identity-mapped sheet was never re-fetched once
# set, and an edited goal kept its old state until a restart (#4106).
_GOALS_SELECT_RELATED: tuple[str, ...] = ()
_GOALS_PREFETCH_RELATED: tuple[str | Prefetch, ...] = ()


def _build_beats(sheet: CharacterSheet) -> list[BeatEntry]:
    """The beats of the character's life (#4124), for the owner and staff only.

    The caller gates on ``privileged``; this builds every beat row. A beat's answers
    are the sheet's distinctions that the beat's own offers name, joined by id.
    """
    rows = [row for row in sheet.origin_slot_rows if row.beat_id is not None]
    if not rows:
        return []
    held: dict[int, str] = {}
    # The sheet's own list (``CharacterSheet.cached_distinctions``): prefetched on the
    # serializer path, read once otherwise.
    for cd in sheet.cached_distinctions:
        held[cd.distinction_id] = cd.distinction.name
    from world.character_creation.offers import LIFE_STAGE_ORDER  # noqa: PLC0415

    rows.sort(key=lambda r: (LIFE_STAGE_ORDER.get(r.beat.life_stage, 99), r.beat.sort_order))
    return [
        BeatEntry(
            beat_id=row.beat_id,
            name=row.beat.name,
            life_stage=row.beat.life_stage,
            prompt=row.beat.prompt,
            unknown=row.unknown,
            line=row.value,
            answers=[
                held[offer.distinction_id]
                for offer in row.beat.answers
                if offer.distinction_id in held
            ],
        )
        for row in rows
    ]


def _build_goals(sheet: CharacterSheet) -> list[GoalEntry]:
    """Build the goals section from the sheet's cached goal rows.

    The caller decides whether the viewer gets the section at all (the owner and
    staff only); this builds every row for one who does, with who can see each goal
    (#5381). Anyone else reads the goals they may see in ``_build_known_for``.
    """
    goals = sheet.goal_rows
    levels = rumor_levels(goals)
    return [
        GoalEntry(
            id=goal.pk,
            title=goal.title,
            description=goal.description,
            ordinal=goal.ordinal,
            points=goal.points,
            status=goal.status,
            visibility=seen_by["visibility"],
            is_shareable=seen_by["is_shareable"],
            public_reach=seen_by["public_reach"],
            secret_level=seen_by["secret_level"],
        )
        for goal in goals
        for seen_by in (visibility_keys_of(goal, levels),)
    ]


def _build_quirks(sheet: CharacterSheet) -> list[QuirkEntry]:
    """The character's likes and struggles for the owner and staff (#5381): every row,
    inactive and hidden ones included. The caller gates on ``privileged``."""
    quirks = sheet.quirk_rows
    levels = rumor_levels(quirks)
    return [
        QuirkEntry(
            id=quirk.pk,
            kind=quirk.kind,
            name=quirk.name,
            description=quirk.description,
            status=quirk.status,
            visibility=seen_by["visibility"],
            is_shareable=seen_by["is_shareable"],
            public_reach=seen_by["public_reach"],
            secret_level=seen_by["secret_level"],
        )
        for quirk in quirks
        for seen_by in (visibility_keys_of(quirk, levels),)
    ]


def _build_known_for(
    sheet: CharacterSheet, request: Request | None, *, identity_revealed: bool
) -> list[KnownForEntry]:
    """``known_for`` for the web sheet: the viewer's character is the one the request
    is on, and ``identity_revealed`` is the sheet's own ``reveal_identity``."""
    from world.relationships.reads import resolve_viewer_sheet  # noqa: PLC0415

    return known_for(
        sheet,
        viewer_sheet=lambda: resolve_viewer_sheet(request),
        identity_revealed=identity_revealed,
    )


def known_for(
    sheet: CharacterSheet,
    *,
    viewer_sheet: Callable[[], CharacterSheet | None],
    identity_revealed: bool,
) -> list[KnownForEntry]:
    """The likes, struggles and goals a viewer who is neither the character's player nor
    staff may read (#5381 rulings 17 to 21): one list, likes first, then struggles, then
    goals.

    Called by the web sheet (``_build_known_for``) and by telnet ``sheet/known``, so the
    two faces read one rule. ``identity_revealed`` says whether this viewer may see the
    character behind the face it presents (``identity_revealed_to_viewer``, the rule
    ``look`` and the sheet share). It is required, and the list is empty without it:
    under a mask the viewer has not seen through, or a named alternate identity, the
    list would name the character behind the face. Only an active entry is listed. A
    well known entry is everyone's; a rumor is shown only when the character the viewer
    is on has learned its secret (``entries_shown_to_others``, the one read rule); a
    private entry never is. ``viewer_sheet`` is called only when an active entry is a
    rumor, so a sheet with none never reads the viewer's own character.
    """
    from world.goals.constants import GoalStatus  # noqa: PLC0415
    from world.quirks.constants import EntryKind, QuirkStatus  # noqa: PLC0415

    if not identity_revealed:
        return []
    quirks = [quirk for quirk in sheet.quirk_rows if quirk.status == QuirkStatus.ACTIVE]
    goals = [goal for goal in sheet.goal_rows if goal.status == GoalStatus.ACTIVE]
    candidates = [entry for entry in (*quirks, *goals) if not entry.is_private]
    if not candidates:
        return []
    viewer = viewer_sheet() if any(entry.is_rumor for entry in candidates) else None
    shown = {id(entry) for entry in entries_shown_to_others(candidates, viewer_sheet=viewer)}
    return [
        *(
            KnownForEntry(
                entry_kind=quirk.kind,
                id=quirk.pk,
                name=quirk.name,
                description=quirk.description,
                public_reach=quirk.public_reach,
            )
            for quirk in quirks
            if id(quirk) in shown
        ),
        *(
            KnownForEntry(
                entry_kind=EntryKind.GOAL,
                id=goal.pk,
                name=goal.title,
                description=goal.description,
                public_reach=goal.public_reach,
            )
            for goal in goals
            if id(goal) in shown
        ),
    ]


# The enemy rows and the Introductions are cached lists on the sheet (ADR-0278/ADR-0298):
# ``sheet.enemy_rows`` and ``sheet.introductions`` each load once per sheet and are
# cleared by their children's saves and deletes, so nothing is prefetched here.
_ACTOR_SHEET_SELECT_RELATED: tuple[str, ...] = ()
_ACTOR_SHEET_PREFETCH_RELATED: tuple[str | Prefetch, ...] = ()


def _build_actor_sheet(
    sheet: CharacterSheet,
    *,
    reveal_identity: bool,
    privileged: bool,
) -> ActorSheetSection:
    """The Actor's Sheet block (#3621).

    The enemy and the Introductions are the real sheet's: the public line and the
    entries show only when the presented identity is revealed (a mask must not leak
    them), and the full enemy row only to the owner, staff and the assigned GM.
    """
    enemies = sheet.enemy_rows
    enemy = enemies[0] if enemies else None
    entries = sheet.introductions
    return ActorSheetSection(
        enemy_public_line=enemy.public_line if enemy is not None and reveal_identity else "",
        enemy=(
            EnemyEntry(
                kind=enemy.kind,
                name=enemy.target_name,
                power_tier=enemy.power_tier,
                reach=enemy.reach,
                degree=enemy.degree,
                price=enemy.price,
                why=enemy.why,
                public_line=enemy.public_line,
                status=enemy.status,
                has_secret=enemy.secret_id is not None,
            )
            if enemy is not None and privileged
            else None
        ),
        introductions=[
            IntroductionEntry(
                id=entry.pk,
                kind=entry.kind,
                title=entry.title,
                body=entry.body,
                created_at=entry.created_at.isoformat(),
            )
            for entry in entries
        ]
        if reveal_identity
        else [],
    )


_PERSONAS_SELECT_RELATED: tuple[str, ...] = ()
_PERSONAS_PREFETCH_RELATED: tuple[str | Prefetch, ...] = (
    Prefetch(
        "personas",
        queryset=Persona.objects.select_related(
            "thumbnail",
            # #1270 — a cover persona presents its own profile's bio + lineage; pull the
            # lineage FKs so the identity builder reads them without extra queries.
            "profile",
            "profile__heritage",
            "profile__family",
            "profile__tarot_card",
            "profile__origin_realm",
        ).prefetch_related(
            # #3648 - the identity section's held-vacancy read (_resolve_vacancy).
            # Nested here, inside the SAME "personas" Prefetch's own queryset,
            # rather than as a second top-level ``personas__organization_memberships``
            # lookup: a second top-level lookup through "personas" can't reuse this
            # Prefetch's already-to_attr'd fetch (its ``prefetch_to`` is the bare
            # attr name, not the "personas" path), so Django would run a second,
            # unfiltered persona query just to redescend - one extra query instead
            # of zero. Nesting here costs exactly the one query this adds.
            Prefetch(
                "organization_memberships",
                queryset=OrganizationMembership.objects.filter(
                    left_at__isnull=True, exiled_at__isnull=True, vacancy__isnull=False
                ).select_related("vacancy"),
                to_attr="cached_vacancy_memberships",
            ),
        ),
        to_attr="cached_personas",
    ),
)


def _resolve_persona_thumbnail(
    persona: Any,
    cached_conditions: Any = None,
) -> str | None:
    """Resolve a persona's thumbnail dynamically (#2196).

    Uses ``resolve_thumbnail()`` to check condition/alt-self overrides.
    Falls back to the persona's own thumbnail when the character can't
    be resolved (edge case for detached personas).

    Args:
        persona: The persona to resolve a thumbnail for.
        cached_conditions: Prefetched active conditions for the character
            (avoids N+1 when iterating multiple personas). When None,
            ``resolve_thumbnail`` queries fresh.
    """
    from world.conditions.thumbnail_services import resolve_thumbnail  # noqa: PLC0415

    try:
        character = persona.character_sheet.character
    except AttributeError:
        return persona_face_url(persona) or None
    return resolve_thumbnail(
        character,
        persona=persona,
        cached_conditions=cached_conditions,
    )


def _build_personas(
    sheet: CharacterSheet,
    *,
    privileged: bool = True,
    active: Persona | None = None,
    active_display_name: str | None = None,
    active_revealed: bool = True,
) -> list[PersonaEntry]:
    """Build the personas section (#1109-aware).

    The full list links every face of the character — a de-anonymization vector — so only the
    owner / staff get it. A non-privileged viewer sees only the *presented* (active) persona,
    rendered with the name already resolved for them; a not-revealed face (anonymous-undiscovered
    or a hidden-link alt) exposes just that name, with no description or thumbnail.
    """
    if privileged:
        # #2196: use prefetched conditions from the character (avoids N+1 per persona).
        # Suppression justified: mutating prefetch on identity-mapped parent; context-over-cache
        # (#2401).
        cached_conditions = getattr(sheet.character, "cached_active_conditions", None)  # noqa: GETATTR_LITERAL
        return [
            PersonaEntry(
                id=persona.pk,
                name=persona.name,
                thumbnail=_resolve_persona_thumbnail(persona, cached_conditions=cached_conditions),
            )
            for persona in sheet.cached_personas
        ]

    if active is None:
        return []
    return [
        PersonaEntry(
            id=active.pk,
            name=active_display_name if active_display_name is not None else active.name,
            thumbnail=(_resolve_persona_thumbnail(active) if active_revealed else None),
        )
    ]


_THEMING_SELECT_RELATED: tuple[str, ...] = ("aura",)
_THEMING_PREFETCH_RELATED: tuple[str | Prefetch, ...] = (aura_shares_prefetch("aura__"),)


def _build_theming(sheet: CharacterSheet) -> ThemingSection:
    """Build the theming section with aura percentages for frontend styling.

    Realm and species are already available in the identity section;
    the frontend can derive CSS classes from those IDs/names directly.
    """
    aura_data: AuraThemingData | None = None
    try:
        aura = sheet.aura
        aura_data = AuraThemingData(
            shares=_aura_share_entries(aura),
            dominant_affinity=_aura_dominant_name(aura),
        )
    except CharacterAura.DoesNotExist:
        pass

    return ThemingSection(aura=aura_data)


_PROFILE_PICTURE_SELECT_RELATED: tuple[str, ...] = (
    "roster_entry__profile_picture__media",
    # portrait_url refuses a look from an ended tenure (#4151), so it reads the tenure.
    "roster_entry__profile_picture__tenure",
)
_PROFILE_PICTURE_PREFETCH_RELATED: tuple[str | Prefetch, ...] = ()

_CURRENT_RESIDENCE_SELECT_RELATED: tuple[str, ...] = ("current_residence__objectdb",)
_CURRENT_RESIDENCE_PREFETCH_RELATED: tuple[str | Prefetch, ...] = ()

_STANDING_SELECT_RELATED: tuple[str, ...] = ()
# Only the covenant roles are prefetched: they hang off the sheet directly, so one
# Prefetch covers them however many the character holds. The memberships and
# reputations are NOT declared here on purpose — they hang off the persona, and a
# top-level ``personas__...`` lookup cannot reuse the ``cached_personas`` Prefetch
# (its ``prefetch_to`` is the bare attr name), so Django re-fetches every persona just
# to redescend. ``_build_standing`` queries the presented persona directly instead:
# two queries instead of three, and none at all for a viewer who may not read them.
_STANDING_PREFETCH_RELATED: tuple[str | Prefetch, ...] = (
    Prefetch(
        "covenant_role_assignments",
        queryset=CharacterCovenantRole.objects.filter(left_at__isnull=True).select_related(
            "covenant", "covenant_role", "rank", "sworn_as"
        ),
    ),
)


def _build_standing(
    active: Persona | None, *, visible: bool, privileged: bool = False
) -> StandingSection:
    """Which houses the presented face belongs to, and what each thinks of them (#3906).

    Gated by ``standing_visibility``, the only sheet tier defaulting to FRIENDS rather
    than SELF: what a house thinks of you is something your friends would know.

    Read off the PRESENTED persona rather than the sheet, which makes it mask-safe for
    free (#1109). It also has to be read here at all rather than by the frontend,
    because every endpoint that serves this data is scoped to personas the REQUESTER
    plays — self-only by design — so a friend asking them gets an empty list, and
    widening them would hand every viewer other people's rows to filter client-side.

    Reputation is the NAMED TIER only, never the raw value
    (``OrganizationReputationSerializer``'s convention, kept here). Beside each tier go the
    newest reason lines (#4448) - why the organization thinks as it does - for the owner and
    staff only: a friend allowed to see the tier is not told what the character did to earn it.
    """
    empty: StandingSection = {"memberships": [], "reputations": []}
    if not visible or active is None:
        return empty

    membership_rows = (
        OrganizationMembership.objects.filter(
            persona=active, left_at__isnull=True, exiled_at__isnull=True
        )
        .select_related("organization", "rank", "vacancy")
        .order_by("organization__name")
    )
    reputation_rows = list(
        OrganizationReputation.objects.filter(persona=active)
        .select_related("organization")
        .order_by("organization__name")
    )
    reasons = reason_lines_by_reputation([row.pk for row in reputation_rows]) if privileged else {}
    return {
        "memberships": [
            OrgMembershipEntry(
                organization_id=row.organization_id,
                organization=row.organization.name,
                title=row.get_title(),
                # #4106: the house's verdict beside the title; "" for the default standing.
                favor=(row.get_favor_display() if row.favor != MembershipFavor.IN_FAVOR else ""),
                favor_note=row.favor_note,
            )
            for row in membership_rows
        ],
        "reputations": [
            OrgReputationEntry(
                organization_id=row.organization_id,
                organization=row.organization.name,
                tier=row.get_tier().value,
                reasons=reasons.get(row.pk, []),
            )
            for row in reputation_rows
        ],
    }


def _build_covenants(
    sheet: CharacterSheet,
    *,
    reveal_identity: bool,
    presented: Persona | None,
    privileged: bool,
) -> list[CovenantRoleEntry]:
    """The covenant roles this character holds. PUBLIC, by Apostate's ruling (#3906).

    Unlike the org memberships beside it, this needs no tier: a covenant role is a
    thing a character IS in the world, the way a title is, and the Titles block on the
    same rail has always been public. It rides the payload only because
    ``CharacterCovenantRoleViewSet`` is self-only for non-staff.

    Public about a FACE, though, not about the body behind it (#4207, #4208). Every
    vow records the persona it was sworn under (``sworn_as``), so the sheet shows the
    rows sworn under the face it is presenting: an alt's sheet shows the alt's
    covenant and not the primary's, a temporary mask (which cannot swear) shows none,
    and nobody learns who is behind a face from this block. A revealed viewer (the
    owner, staff, someone who has discovered the link) sees every row, each naming
    its face when that is not the face in front of them.
    """
    presented_id = presented.pk if presented is not None else None
    rows = sheet.covenant_role_assignments.all()
    # Rows sworn under another of the character's faces reach a viewer who may read
    # the link between the faces: the owner and staff always; on an alt, anyone the
    # alt is revealed to (they have discovered the primary behind it). On the primary
    # face ``reveal_identity`` is true for everyone, since the face IS the identity,
    # so it says nothing about the alts and they stay hidden there.
    presented_is_primary = presented is None or presented.persona_type == PersonaType.PRIMARY
    show_every_face = privileged or (reveal_identity and not presented_is_primary)
    if not show_every_face:
        rows = [row for row in rows if row.sworn_as_id == presented_id]
    return [
        CovenantRoleEntry(
            id=row.pk,
            covenant_id=row.covenant_id,
            covenant=row.covenant.name,
            role=row.covenant_role.name,
            rank=row.rank.name,
            engaged=row.engaged,
            sworn_as="" if row.sworn_as_id == presented_id else row.sworn_as.name,
        )
        for row in rows
    ]


# #4151: the looks are read through world.roster.services.gallery (one query for the
# gallery, one for the current player's hides), so nothing is prefetched for them here.
_LOOKS_SELECT_RELATED: tuple[str, ...] = ()
_LOOKS_PREFETCH_RELATED: tuple[str | Prefetch, ...] = ()


def _build_looks(sheet: CharacterSheet) -> list[LookEntry]:
    """The plate's strip (#3898, #4151): every look the character may show, worn first.

    A look is a picture with a saved 4:5 crop, from the current player's uploads or the
    character's own art; hidden art and NSFW pictures never appear (an NSFW picture
    cannot be a look). ``url`` is the cropped URL, the same one every portrait reads.
    """
    roster_entry = sheet.roster_entry
    if roster_entry is None:
        return []
    # Two queries: the gallery and the current player's hides. The worn look is marked
    # from that same list rather than re-checked through worn_look, which would read
    # the hides a second time.
    worn_id = roster_entry.profile_picture_id
    entries = [
        LookEntry(
            tenure_media_id=link.pk,
            url=look_url(link) or "",
            title=link.media.title,
            look=link.look.name if link.look is not None else "",
            is_current=link.pk == worn_id,
        )
        for link in gallery_for(roster_entry, include_hidden=False)
        if link.is_look and not link.media.is_nsfw
    ]
    entries.sort(key=lambda row: not row["is_current"])
    return entries


def _alternate_self_worn(sheet: CharacterSheet) -> bool:
    """Whether the character is wearing an alternate self (a prefetched read, no query)."""
    worn = sheet.active_alternate_self_or_none
    return worn is not None and worn.alternate_self_id is not None


def _build_profile_picture(
    sheet: CharacterSheet, active: Persona | None, shows_real_face: bool
) -> str | None:
    """The worn look's cropped URL, or None (#4151: the crop every surface shows).

    Query-free through ``portrait_url`` and the select_related above. A viewer who has not
    seen through the presented face gets that face's own portrait or the placeholder, never
    the real character's look (#4889).
    """
    if not shows_real_face:
        worn = sheet.active_alternate_self_or_none
        alt_self = worn.alternate_self if worn is not None else None
        # A self tied to another mask keeps its picture off this one (#4889).
        belongs_here = alt_self is not None and (
            alt_self.persona_id is None or active is None or alt_self.persona_id == active.pk
        )
        if belongs_here and alt_self.thumbnail_id is not None:
            return alt_self.thumbnail.cloudinary_url
        return (persona_face_url(active) if active is not None else "") or (
            placeholder_portrait_url()
        )
    roster_entry = sheet.roster_entry
    if roster_entry is None:
        return None
    return portrait_url(roster_entry)


def _build_current_residence(sheet: CharacterSheet) -> IdNameRef | None:
    """Build the current_residence field: ``{id, name}`` or ``None``.

    Returns ``None`` when no residence is set. The room name is read from
    the linked ObjectDB (RoomProfile.objectdb.db_key).
    """
    rp = sheet.current_residence
    if rp is None:
        return None
    return IdNameRef(id=rp.pk, name=rp.objectdb.db_key)


# --- Section registry for queryset aggregation ---


def _build_domains(sheet: CharacterSheet, *, privileged: bool) -> list[OrgDomainEntry]:
    """Build the Estate section's Domains block: the land this character's orgs hold.

    The point is discovery, and it is Apostate's ruling (#3901): a player coming onto a
    roster character may have no idea their house holds a keep, or where it is. Nothing
    else on the sheet could ever tell them, so the block names the domain, whose it is,
    and where.

    The gate is ACTIVE membership and nothing more. A domain is the organization's, and
    that a house holds a given stretch of land is not a secret anyone in the world keeps;
    whether this character may walk into it is a different question, answered by
    ``LocationTenancy`` against the land itself rather than by anything here.

    Owner and staff only, because the whole Estate section is. Dropped for everyone else
    along with the purse and the law.
    """
    if not privileged:
        return []

    # ONE query, joined from the personas the sheet already has. A prefetch chain was
    # the first shape tried and was the wrong one twice over: a top-level
    # ``personas__organization_memberships`` lookup cannot reuse the ``cached_personas``
    # Prefetch (its ``prefetch_to`` is the bare attr name), so Django re-fetched every
    # persona to redescend; and nesting it needed a ``to_attr`` on an idmapper parent,
    # which ADR-0278 forbids. Joining costs one query instead of two and needs neither.
    persona_ids = [
        persona.pk
        for persona in (
            sheet.cached_personas if hasattr(sheet, "cached_personas") else sheet.personas.all()
        )
    ]
    if not persona_ids:
        return []

    domains = (
        Domain.objects.filter(
            owner_org__memberships__persona_id__in=persona_ids,
            owner_org__memberships__left_at__isnull=True,
            owner_org__memberships__exiled_at__isnull=True,
        )
        .select_related("area", "owner_org")
        # A character with two personas in the same house reads one keep, not two.
        .distinct()
        .order_by("owner_org__name", "name")
    )
    return [
        OrgDomainEntry(
            id=domain.pk,
            name=domain.name,
            organization=domain.owner_org.name if domain.owner_org_id else "",
            where=domain.area.name,
        )
        for domain in domains
    ]


def _keyring_persona_ids(sheet: CharacterSheet) -> list[int]:
    """Return persona ids from the serializer's prefetched or regular relation."""
    try:
        personas = sheet.cached_personas
    except AttributeError:
        personas = sheet.personas.all()
    return [persona.pk for persona in personas]


def _keyring_entry(grant) -> KeyringEntry | None:
    """Convert a location grant into a keyring row."""
    if grant.room_profile is not None:
        place = grant.room_profile.objectdb.db_key
        where = grant.room_profile.area.name if grant.room_profile.area else ""
    elif grant.area is not None:
        place, where = grant.area.name, ""
    else:
        return None
    granted_by = ""
    if grant.granted_by is not None:
        with contextlib.suppress(AttributeError):
            granted_by = grant.granted_by.name
    return KeyringEntry(
        id=grant.pk,
        place=place,
        where=where,
        rung=LocationRole(grant.kind).label,
        through=grant.tenant_organization.name if grant.tenant_organization else "",
        granted_by=granted_by,
    )


def _build_keyring(sheet: CharacterSheet, *, privileged: bool) -> list[KeyringEntry]:
    """Build the Estate keyring for a privileged viewer."""
    if not privileged:
        return []
    persona_ids = _keyring_persona_ids(sheet)
    if not persona_ids:
        return []
    org_ids = set(
        OrganizationMembership.objects.filter(
            persona_id__in=persona_ids, left_at__isnull=True, exiled_at__isnull=True
        ).values_list("organization_id", flat=True)
    )
    now = timezone.now()
    grants = (
        LocationTenancy.objects.filter(
            models.Q(tenant_persona_id__in=persona_ids)
            | models.Q(tenant_organization_id__in=org_ids)
        )
        .filter(models.Q(ends_at__isnull=True) | models.Q(ends_at__gt=now))
        .select_related(
            "room_profile__objectdb",
            "room_profile__area",
            "area",
            "tenant_organization",
            "granted_by",
        )
        .order_by("room_profile__objectdb__db_key", "area__name")
    )
    return [entry for grant in grants if (entry := _keyring_entry(grant)) is not None]


_MENTORS_SELECT_RELATED: tuple[str, ...] = ()
# Both directions of the vow, each with the covenant it was sworn in and the other
# party's ObjectDB, so naming a bond costs nothing further. No ``to_attr`` (ADR-0278).
_MENTORS_PREFETCH_RELATED: tuple[str | Prefetch, ...] = (
    Prefetch(
        "mentor_bonds_as_mentor",
        queryset=MentorBond.objects.active().select_related(
            "covenant", "sidekick_sheet__character"
        ),
    ),
    Prefetch(
        "mentor_bonds_as_sidekick",
        queryset=MentorBond.objects.active().select_related("covenant", "mentor_sheet__character"),
    ),
)


def _build_mentors(sheet: CharacterSheet, *, privileged: bool) -> list[MentorBondEntry]:
    """Build the Mentors block on Ties: who took this character on, and whom they took on.

    Owner and staff only. A Mentor's Vow is sworn inside a covenant, and the rest of what
    a covenant knows about a character is already owner-only on this page (the covenant
    roles under Standing), so publishing the bond to every visitor would say more about
    the covenant than about the character.

    The other party is named by the face they swore their vow in that covenant as (#5403).
    Both directions are returned in one list, each row saying which the other party is.
    """
    if not privileged:
        return []

    entries: list[MentorBondEntry] = [
        MentorBondEntry(
            id=bond.pk,
            name=sworn_name(bond.covenant, bond.mentor_sheet),
            role="Mentor",
            covenant=bond.covenant.name,
        )
        for bond in sheet.mentor_bonds_as_sidekick.all()
    ]
    entries.extend(
        MentorBondEntry(
            id=bond.pk,
            name=sworn_name(bond.covenant, bond.sidekick_sheet),
            role="Student",
            covenant=bond.covenant.name,
        )
        for bond in sheet.mentor_bonds_as_mentor.all()
    )
    return entries


def _active_tie_sides(sheet: CharacterSheet) -> list:
    """Every active side of this sheet's ties, in ONE query, shaped for the cast (#3957).

    Read once per payload and handed to both ties consumers (``_build_ties`` and
    ``_ties_ap_this_week``) rather than each fetching its own: a sheet with no ties then
    costs exactly one ties query for the whole block, which is what
    ``test_query_count_bounded`` measures (#3957 CI round — the block was costing four on
    a sheet with none).
    """
    from world.relationships.models import RelationshipLabel  # noqa: PLC0415

    return list(
        sheet.relationships_as_source.filter(is_active=True)
        .select_related(
            "source_persona",
            "target",
            "target_persona",
            "target__roster_entry",
            "target_companion",
        )
        .prefetch_related(
            # Why this is suppressed (#3957 review): a Prefetch without to_attr writes
            # _prefetched_objects_cache["labels"] onto an idmapper-shared side exactly as a
            # bare string does. Contained because this queryset's own rows are the only ones
            # read here; never read .labels.all() off a side this queryset did not load.
            Prefetch(  # noqa: PREFETCH_STRING - re-prefetched on every queryset that reads it
                "labels",
                queryset=RelationshipLabel.objects.select_related(
                    "type", "type__counterpart", "replaced__type", "declared_by_tenure"
                ).order_by("since"),
            )
        )
        .order_by("-updated_at")
    )


def _build_ties(
    sides: list, viewer_sheet, *, privileged: bool, is_staff: bool = False
) -> list[TieCardEntry]:
    """The cast (#3957): one card per active side, shaped for who is looking.

    Owner and staff see every card with numbers; the other party of a tie sees that
    card's known labels and numbers; anyone else sees public labels and the first line
    of the summary, and a tie with no public label is not on their list at all. Companion
    cards (``target_companion`` set) are owner/staff-only — a companion has no player of
    its own to weigh being named on a public tie card. Batched via ``reads.build_tie_page``
    (#3957 review): one query each for the reverse sides, the open threads and the tier
    ladder, regardless of how many ties are on the page.

    ``sides`` comes from ``_active_tie_sides`` already evaluated, and an empty one returns
    before ``build_tie_page`` is entered at all (#3957 CI round): its batched reads are
    per-page, not per-row, so a sheet with no ties was still paying for the tier ladder it
    would never read.

    A card names the face the tie is with (#5403). Anyone but the owner and staff sees a
    card only where they may know the face holding it is this character's, so a mask's tie
    never appears on the sheet of the person under it. The character ids of the other face
    are sent only to a viewer who knows who is behind it.
    """
    from world.relationships.constants import TieAudience  # noqa: PLC0415
    from world.relationships.faces import face_is_known  # noqa: PLC0415
    from world.relationships.reads import (  # noqa: PLC0415
        build_tie_page,
        entry_id_for,
        has_open_public_label,
    )

    if not sides:
        return []
    visible_sides = [
        side
        for side in sides
        if privileged
        or (
            side.target_companion_id is None
            and face_is_known(side.source_persona, viewer_sheet=viewer_sheet)
        )
    ]
    # No per-card AP field on TieCardEntry (that total lives in _ties_ap_this_week instead),
    # so skip build_tie_page's allocation lookup entirely rather than fetch-and-discard it
    # once per OWNER/STAFF-visible side (#3957 review).
    rows = build_tie_page(
        visible_sides, viewer_sheet=viewer_sheet, is_staff=privileged, include_allocation=False
    )
    cards: list[TieCardEntry] = []
    for row in rows:
        side = row["side"]
        if row["audience"] == TieAudience.THIRD_PARTY and not has_open_public_label(
            side.labels.all()
        ):
            continue
        # The owner knows what the character holding the tie knows.
        other_known = face_is_known(
            side.target_persona,
            viewer_sheet=side.source if privileged else viewer_sheet,
            is_staff=is_staff,
        )
        cards.append(
            TieCardEntry(
                relationship_id=side.pk,
                other_name=side.target_name,
                other_sheet_id=side.target_id if other_known else None,
                other_entry_id=entry_id_for(side.target) if other_known else None,
                other_companion_id=side.target_companion_id,
                labels=[
                    TieLabelEntry(
                        # Already on the row (``label_payload``'s "id"), so keying the
                        # chips on the label itself costs no extra query.
                        label_id=label["id"],
                        type_name=label["type_name"],
                        awareness=label["awareness"],
                        # Already on the row: ``label_payload`` reads it off the
                        # select_related ``type``, so colouring the cast's chips costs
                        # nothing the card was not already paying for.
                        valence=label["type_valence"],
                        is_former=label["ended_at"] is not None,
                        is_mutual=label["is_mutual"],
                    )
                    for label in row["labels"]
                ],
                depth=row["depth"],
                tier=row["tier"],
                summary_line=side.summary.split("\n", 1)[0][:160],
                thread=(
                    f"Thread, level {row['thread']['level']}, {row['thread']['resonance_name']}"
                    if row["thread"]
                    else None
                ),
            )
        )
    return cards


def _ties_ap_this_week(sides: list) -> int:
    """Total AP the owner has set across the sides on their cast this week (#3957).

    Takes the sides ``_active_tie_sides`` already loaded, so a sheet with no ties answers
    0 without a query (#3957 CI round) and a sheet with ties still costs exactly one SUM.
    Scoped to those active sides deliberately: a frozen side is the one the weekly turn
    refuses to pay (``process_weekly_relationship_allocations`` filters
    ``relationship__is_active=True``) and is not on the cast either, so counting its AP
    in the ledger line would promise the owner depth nothing will buy.
    """
    from world.relationships.models import RelationshipAllocation  # noqa: PLC0415

    if not sides:
        return 0
    total = RelationshipAllocation.objects.filter(
        relationship_id__in=[side.pk for side in sides]
    ).aggregate(total=models.Sum("ap_amount"))["total"]
    return total or 0


_WORN_SELECT_RELATED: tuple[str, ...] = ()
# The layer walk reads the template's `is_revealing` and both silhouettes, so they are
# selected here rather than left to fire one query per worn piece. No ``to_attr``
# (ADR-0278): ``sheet.equipped_items.all()`` reads the prefetch cache directly.
_WORN_PREFETCH_RELATED: tuple[str | Prefetch, ...] = (
    Prefetch(
        "equipped_items",
        queryset=EquippedItem.objects.select_related(
            "item_instance",
            "item_instance__template",
            "item_instance__silhouette",
            "item_instance__template__silhouette",
        ),
    ),
)


def _build_worn(
    sheet: CharacterSheet, *, privileged: bool, request: Request | None = None
) -> list[WornEntry]:
    """Build the Wearing block: what the character has on, as this viewer would see it.

    Visibility is not a permission tier. Another viewer reads ``visible_worn_items_for``,
    the one list of what a viewer sees worn (the layer walk, and no piece concealed from
    them, #5403). The owner and staff keep every piece, one the layer walk covers flagged
    so the sheet can say it is there and unseen.

    This lives on the sheet rather than on the equipped-items endpoint deliberately. That
    endpoint refuses anyone but the character's own player, which would make the whole
    block vanish for every visitor — and worn things are the most visible things a
    character has.
    """
    rows = list(sheet.equipped_items.all())
    if not rows:
        return []
    visibility = compute_worn_visibility(rows)
    shown = None if privileged else _seen_worn_ids(sheet, request)

    entries: list[WornEntry] = []
    seen: set[int] = set()
    for row in rows:
        instance = row.item_instance
        # A piece covering several regions has a row per region; it is one thing worn.
        if instance.pk in seen:
            continue
        seen.add(instance.pk)
        is_hidden = not visibility.is_visible(instance.pk)
        if shown is not None and instance.pk not in shown:
            continue
        # The owner and staff read a natural weapon in its own block (#4898), so it is
        # not listed twice; anyone else sees it here, as anything worn on the skin.
        if privileged and instance.natural_weapon_gift_id is not None:
            continue
        entries.append(
            WornEntry(
                id=instance.pk,
                name=instance.display_name,
                description=instance.display_description,
                is_hidden=is_hidden,
            )
        )
    return entries


def _seen_worn_ids(sheet: CharacterSheet, request: Request | None) -> set[int]:
    """The ids of the worn items the character looking at this sheet can see."""
    from world.items.services.appearance import visible_worn_items_for  # noqa: PLC0415
    from world.relationships.reads import resolve_viewer_sheet  # noqa: PLC0415

    viewer = resolve_viewer_sheet(request)
    observer = viewer.character if viewer is not None else None
    return {
        worn.item_instance.pk for worn in visible_worn_items_for(sheet.character, observer=observer)
    }


def _build_natural_weapons(sheet: CharacterSheet) -> list[NaturalWeaponEntry]:
    """The natural weapons the character holds (#4898): owner and staff only.

    One query for the weapons; a sheet with none stops there. A sheet with some pays two
    more, fixed however many it holds: their attached facets and the gift rows saying how
    each gift reached the character (a species grant or another way). Plain queries, not
    a sheet prefetch: the sheet is idmapper-shared and a ``to_attr`` prefetch that already
    ran once is skipped, so a weapon gained mid-session would never show.
    """
    weapons = list(
        ItemInstance.objects.in_play()
        .filter(holder_character_sheet=sheet, natural_weapon_gift__isnull=False)
        .select_related(
            "template", "template__weapon_damage_type", "quality_tier", "natural_weapon_gift"
        )
        .order_by("pk")
    )
    if not weapons:
        return []
    facets: dict[int, list[ItemFacet]] = {}
    for row in (
        ItemFacet.attached()
        .filter(item_instance__in=weapons)
        .select_related("facet")
        .order_by("facet__name", "pk")
    ):
        facets.setdefault(row.item_instance_id, []).append(row)
    species_gift_ids = set(
        CharacterGift.objects.filter(
            character=sheet,
            gift_id__in={weapon.natural_weapon_gift_id for weapon in weapons},
            origin=AcquisitionOrigin.SPECIES_GRANT,
        ).values_list("gift_id", flat=True)
    )
    entries: list[NaturalWeaponEntry] = []
    for weapon in weapons:
        attached = facets.get(weapon.pk, [])
        damage_type = weapon.effective_weapon_damage_type
        entries.append(
            NaturalWeaponEntry(
                id=weapon.pk,
                name=weapon.display_name,
                gift_name=weapon.natural_weapon_gift.name,
                from_species=weapon.natural_weapon_gift_id in species_gift_ids,
                damage=weapon.effective_weapon_damage,
                damage_type=damage_type.name if damage_type else "",
                facets=[row.facet.name for row in attached],
                facets_used=sum(1 for row in attached if not row.is_inherent),
                facet_capacity=weapon.template.facet_capacity,
            )
        )
    return entries


#: The style and the rows its section names, joined onto the sheet's own query (#4921).
_COMBAT_STYLE_SELECT_RELATED: tuple[str, ...] = (
    "combat_style",
    "combat_style__hit_stat",
    "combat_style__skill",
)
_COMBAT_STYLE_PREFETCH_RELATED: tuple[str | Prefetch, ...] = ()


def _build_combat_style(sheet: CharacterSheet) -> CombatStyleSection | None:
    """The character's combat style (#4921): owner and staff only, None without one.

    The style rides the sheet's own query (``_COMBAT_STYLE_SELECT_RELATED``), so a sheet
    with no style pays nothing. One with a style pays four plain queries, fixed however
    many kinds, Traditions or vows it has: its gear kinds, the character's value in its
    skill, the Tradition to name (the character's active one first) and its vows. Plain
    reads, not a sheet prefetch, since an idmapper-shared sheet skips a ``to_attr``
    prefetch that already ran once.
    """
    style = sheet.combat_style
    if style is None:
        return None
    from world.covenants.models import CombatStyleGear  # noqa: PLC0415
    from world.covenants.style_profile import armor_kinds, weapon_kinds  # noqa: PLC0415

    held = list(
        CombatStyleGear.objects.filter(style=style).values_list("gear_archetype", flat=True)
    )
    skill = style.skill
    skill_value = 0
    if skill is not None:
        skill_value = skill_rating(sheet, skill)
    from django.db.models import Exists, OuterRef  # noqa: PLC0415

    from world.magic.models import CharacterTradition, Tradition  # noqa: PLC0415

    held_tradition = CharacterTradition.objects.filter(
        character=sheet, tradition=OuterRef("pk"), left_at__isnull=True
    )
    tradition = (
        Tradition.objects.filter(combat_styles=style)
        .annotate(held=Exists(held_tradition))
        .order_by("-held", "sort_order", "name")
        .values_list("name", flat=True)
        .first()
    )
    vows = list(style.compatible_roles.order_by("name").values_list("name", flat=True))
    return CombatStyleSection(
        id=style.pk,
        name=style.name,
        description=style.description,
        defense_style=style.defense_style,
        defense_style_display=style.get_defense_style_display(),
        armor_share_tenths=style.armor_share_tenths,
        hit_stat_name=style.hit_stat.name if style.hit_stat is not None else None,
        weapon_kinds=weapon_kinds(held),
        armor_kinds=armor_kinds(held),
        skill_name=skill.name if skill is not None else "",
        skill_value=skill_value,
        tradition_name=tradition,
        vows=vows,
    )


_ALL_SECTIONS: tuple[tuple[tuple[str, ...], tuple[str | Prefetch, ...]], ...] = (
    (_CAN_EDIT_SELECT_RELATED, _CAN_EDIT_PREFETCH_RELATED),
    (_IDENTITY_SELECT_RELATED, _IDENTITY_PREFETCH_RELATED),
    (_APPEARANCE_SELECT_RELATED, _APPEARANCE_PREFETCH_RELATED),
    (_STATS_SELECT_RELATED, _STATS_PREFETCH_RELATED),
    (_SKILLS_SELECT_RELATED, _SKILLS_PREFETCH_RELATED),
    (_PATH_DETAIL_SELECT_RELATED, _PATH_DETAIL_PREFETCH_RELATED),
    (_DISTINCTIONS_SELECT_RELATED, _DISTINCTIONS_PREFETCH_RELATED),
    (_MAGIC_SELECT_RELATED, _MAGIC_PREFETCH_RELATED),
    (_STORY_SELECT_RELATED, _STORY_PREFETCH_RELATED),
    (_GOALS_SELECT_RELATED, _GOALS_PREFETCH_RELATED),
    (_ACTOR_SHEET_SELECT_RELATED, _ACTOR_SHEET_PREFETCH_RELATED),
    (_PERSONAS_SELECT_RELATED, _PERSONAS_PREFETCH_RELATED),
    (_THEMING_SELECT_RELATED, _THEMING_PREFETCH_RELATED),
    (_PROFILE_PICTURE_SELECT_RELATED, _PROFILE_PICTURE_PREFETCH_RELATED),
    (_CURRENT_RESIDENCE_SELECT_RELATED, _CURRENT_RESIDENCE_PREFETCH_RELATED),
    (_LOOKS_SELECT_RELATED, _LOOKS_PREFETCH_RELATED),
    (_STANDING_SELECT_RELATED, _STANDING_PREFETCH_RELATED),
    (_WORN_SELECT_RELATED, _WORN_PREFETCH_RELATED),
    (_MENTORS_SELECT_RELATED, _MENTORS_PREFETCH_RELATED),
    (_COMBAT_STYLE_SELECT_RELATED, _COMBAT_STYLE_PREFETCH_RELATED),
)


def get_character_sheet_queryset() -> QuerySet[CharacterSheet]:
    """Build the optimized queryset aggregating all section prefetch declarations.

    Each section declares its own ``select_related`` and ``prefetch_related``
    needs.  This function deduplicates them and returns a single queryset
    that satisfies every builder.
    """
    seen_select: set[str] = set()
    all_select: list[str] = []
    seen_prefetch: set[str] = set()
    all_prefetch: list[str | Prefetch] = []

    for select_related, prefetch_related in _ALL_SECTIONS:
        for sr in select_related:
            if sr not in seen_select:
                seen_select.add(sr)
                all_select.append(sr)
        for pr in prefetch_related:
            # Keyed on where the prefetch lands (its ``to_attr`` when set), so two
            # sections can prefetch one relation into different attributes (the stats
            # and skill ratings both read ``trait_values``, #5010).
            key = pr.prefetch_to if isinstance(pr, Prefetch) else pr
            if key not in seen_prefetch:
                seen_prefetch.add(key)
                all_prefetch.append(pr)

    return (
        CharacterSheet.objects.select_related(
            "character",
            *all_select,
            # #2196: prefetch the character's display data and active alternate
            # self so resolve_thumbnail() doesn't fire extra queries.
            "character__display_data",
            "active_alternate_self",
            "active_alternate_self__alternate_self",
            "active_alternate_self__alternate_self__thumbnail",
        )
        .prefetch_related(*all_prefetch)
        .prefetch_related(
            # #2196: prefetch the character's active condition instances so
            # resolve_thumbnail() doesn't fire per-persona queries in _build_personas.
            Prefetch(
                "character__condition_instances",
                queryset=ConditionInstance.objects.select_related(
                    "condition", "current_stage"
                ).filter(
                    is_suppressed=False,
                ),
                to_attr="cached_active_conditions",
            )
        )
    )


class CharacterSheetSerializer(serializers.Serializer):
    """Read-only serializer for character sheet data, rooted on CharacterSheet.

    Uses to_representation to delegate to builder functions, eliminating
    SerializerMethodField boilerplate. Each builder returns a TypedDict
    that serves as the type contract for its section.
    """

    def to_representation(self, instance: Any) -> dict[str, Any]:
        sheet: CharacterSheet = instance
        request: Request | None = self.context.get("request")
        roster_entry = sheet.roster_entry
        user = request.user if request else None

        # Per-viewer identity gating (#1109): close the de-anonymization leaks. Only the owner /
        # staff see the full secret alt list (which would link every face); a non-privileged
        # viewer of a character presenting a NON-PRIMARY face (an anonymous mask, or a named
        # alt with a hidden link) never sees the character's real name / bio. "Privileged" =
        # staff, or the viewer's account currently plays this character (query-free, prefetched).
        privileged = _viewer_is_privileged(sheet, user)
        active = _resolve_active_persona(sheet)
        # #3957 — the ties block's one read, shared by the cast and the weekly AP total
        # below. Both consumers take the evaluated list, so neither fires a query of its
        # own and a sheet with no ties pays for this lookup alone.
        tie_sides = _active_tie_sides(sheet)
        # Who is looking, as which of their own characters (#3957, #4413): the one sheet whose
        # discoveries and sight decide what a mask reveals, and whose audience each tie card
        # takes. Read only when something asks: a mask to a non-privileged viewer, or a tie;
        # a plain face with no ties never reads the viewer's player data.
        viewer_sheet = _viewer_sheet_if_needed(request, active, privileged, tie_sides)
        display_name, reveal_identity = _resolve_presented_identity(
            sheet, active, user, privileged, viewer_sheet
        )
        # #1271: player-controlled visibility tier per mechanical section. ``access`` is the
        # viewer's openness level (SELF=2 privileged, FRIENDS=1 friends list, PUBLIC=0); a
        # section shows when access meets its tier. Defaults are SELF, so this preserves the
        # #1109 "private by default" behaviour until a player opens a section up.
        # #5403: while the character is masked the sheet uses masked permissions, so a tier
        # she opened to friends or everyone does not reach another viewer.
        masked = _presents_a_mask(sheet, active)
        access = _viewer_access_level(sheet, request, privileged, masked=masked)
        show_stats = _section_visible(access, sheet.stats_visibility)
        show_skills = _section_visible(access, sheet.skills_visibility)
        show_magic = _section_visible(access, sheet.magic_visibility)
        # Goals, likes and struggles have no tier: each entry says who can see it
        # (#5381, replacing #4106's "never public"). The owner and staff read every
        # entry in ``goals`` and ``quirks``; anyone else reads ``known_for``, the well
        # known entries and the rumors their own character has learned. Sharing a
        # private entry with chosen others is #4113 and is not built.
        show_goals = privileged
        # #3906 — the only tier defaulting to FRIENDS rather than SELF.
        show_standing = _section_visible(access, sheet.standing_visibility)
        # #1270 — bio (concept/quote/story) reads from the presented face's profile: the real
        # one when revealed, a cover persona's own when presenting one, else blank.
        bio_profile = _presented_bio_profile(sheet, active, reveal_identity=reveal_identity)
        # #4889: the real character's portrait and looks reach the owner, staff and a viewer
        # who has seen through the presented face, and never a viewer of a mask or of a worn
        # alternate self, which show their own picture or the placeholder.
        # #5403: a kit disguise over the primary face hides the real face as it hides the name,
        # so this reads the same "viewer reads the true character" answer the identity does.
        true_character = _reads_true_character(
            sheet, reveal_identity=reveal_identity, privileged=privileged
        )
        shows_real_face = privileged or (true_character and not _alternate_self_worn(sheet))
        # #5403: the identity and appearance sections read one composition of the body.
        reading = _read_face(sheet, active, reveal_identity=reveal_identity, privileged=privileged)

        identity = _build_identity(
            sheet,
            display_name=display_name,
            reveal_identity=reveal_identity,
            bio_profile=bio_profile,
            privileged=privileged,
        )
        if not true_character:
            identity = _with_face_claims(identity, reading.claims)

        payload = {
            "id": sheet.pk,
            "can_edit": can_edit_character_sheet(user, roster_entry) if user else False,
            "identity": identity,
            "appearance": _build_appearance(
                sheet,
                reveal_identity=reveal_identity,
                privileged=privileged,
                reading=reading,
            ),
            # #3988 — the stored values staff edit mode edits; None for anyone else.
            "staff_edit": _build_staff_edit(sheet) if can_edit_npc_sheet(user, sheet) else None,
            **_build_stat_sections(sheet, show=show_stats),
            **_bonus_and_secret_sections(sheet, show_stats=show_stats, privileged=privileged),
            "skills": _build_skills(sheet) if show_skills else [],
            "path": _build_path_detail(sheet),
            "distinctions": _build_distinctions(sheet, privileged=privileged),
            "magic": _build_magic(sheet, privileged=privileged) if show_magic else None,
            # Story reads from the presented face's profile (cover identities show their own).
            "story": _build_story(sheet=sheet, bio_profile=bio_profile, privileged=privileged),
            "goals": _build_goals(sheet) if show_goals else [],
            # What another viewer may read of the three (#5381): never under a mask or
            # a hidden alt, where the list would name the character behind the face.
            "known_for": (
                []
                if privileged
                else _build_known_for(sheet, request, identity_revealed=reveal_identity)
            ),
            # #3906 — Ties' rail. Standing rides its own tier; covenant roles are
            # public, the way the Titles block beside them has always been, but only
            # for a revealed identity (#4207).
            "standing": _build_standing(active, visible=show_standing, privileged=privileged),
            "covenants": _build_covenants(
                sheet, reveal_identity=reveal_identity, presented=active, privileged=privileged
            ),
            "actor_sheet": _build_actor_sheet(
                sheet,
                reveal_identity=reveal_identity,
                privileged=privileged,
            ),
            "personas": _build_personas(
                sheet,
                privileged=privileged,
                active=active,
                active_display_name=display_name,
                active_revealed=reveal_identity,
            ),
            # #5403: the raw aura. Another character's is read only with a sight.
            "theming": _build_theming(sheet) if privileged else ThemingSection(aura=None),
            "profile_picture": _build_profile_picture(sheet, active, shows_real_face),
            **_build_face_details(sheet, request, privileged, access, shows_real_face),
            "plate_ink": sheet.plate_ink,
            # Worn things are visible things, so this is ungated by tier: what the viewer
            # can see decides, and a covered piece is owner-only.
            "worn": _build_worn(sheet, privileged=privileged, request=request),
            # Ties' Mentors block. Owner and staff only, like the covenant roles it
            # sits beside.
            "mentors": _build_mentors(sheet, privileged=privileged),
            # Estate's Domains block: land the character's organizations hold. Gated on
            # active membership alone (#3901) — the land is the organization's, and
            # whether this character may enter it is a tenancy question, not this one.
            "domains": _build_domains(sheet, privileged=privileged),
            "keyring": _build_keyring(sheet, privileged=privileged),
            # Ties' cast (#3957): one card per active side, shaped per-viewer; the
            # weekly AP total is owner/staff-only, like the allocations it sums. Both
            # read the SAME loaded sides, so the block costs one query on a sheet with
            # no ties rather than one per consumer plus their batched reads.
            "ties": _build_ties(
                tie_sides, viewer_sheet, privileged=privileged, is_staff=bool(user.is_staff)
            ),
            **_owner_only_sections(sheet, tie_sides, privileged=privileged),
        }
        if masked and not privileged:
            _withhold_her_own_record(payload)
        return payload


def _withhold_her_own_record(payload: dict[str, Any]) -> None:
    """Blank what the sheet reads off a masked character's own record (#5403).

    None of these has a visibility tier of its own, so masked permissions do not reach
    them, and each would say who wears the face. A viewer who has seen through the mask
    reads none of them either, as with the tiered sections.
    """
    payload["identity"].update(path=None, worship=None, vacancy=None)
    payload["story"].update(origin_story_state=OriginStoryState.NOT_STARTED, origin_slots=[])
    payload.update(
        distinctions=[],
        path=None,
        known_for=[],
        actor_sheet=ActorSheetSection(enemy_public_line="", enemy=None, introductions=[]),
        ties=[],
        plate_ink=PlateInk.EMBER,
    )


def _viewer_sheet_if_needed(
    request: Request | None,
    active: Persona | None,
    privileged: bool,
    tie_sides: list[Any],
) -> CharacterSheet | None:
    """Who is looking, as which of their own characters (#3957, #4413), read only when
    something asks: a mask to a non-privileged viewer, or a tie."""
    from world.relationships.reads import resolve_viewer_sheet  # noqa: PLC0415

    masked = active is not None and active.is_fake_name and not privileged
    return resolve_viewer_sheet(request) if masked or tie_sides else None


def _owner_only_sections(
    sheet: CharacterSheet, tie_sides: list[Any], *, privileged: bool
) -> dict[str, Any]:
    """The payload's sections only the owner and staff read, empty for anyone else.

    Beats (#4124), the likes and struggles (#5381), claws, a bite or horns a gift gave them
    (#4898), how the character was taught to fight with its skill value (#4921) and the
    weekly AP total of the ties block (#3957).
    """
    return {
        "quirks": _build_quirks(sheet) if privileged else [],
        "beats": _build_beats(sheet) if privileged else [],
        "natural_weapons": _build_natural_weapons(sheet) if privileged else [],
        "combat_style": _build_combat_style(sheet) if privileged else None,
        "ties_ap_this_week": _ties_ap_this_week(tie_sides) if privileged else None,
    }


def _bonus_and_secret_sections(
    sheet: CharacterSheet, *, show_stats: bool, privileged: bool
) -> dict[str, Any]:
    """The payload's ``bonuses`` and ``secrets`` (#5206).

    The Bonuses band follows the stats section's visibility. The own secrets are Knowledge's
    (owner ruling 2026-11-26): what the character knows about itself, the owner's and
    staff's only.
    """
    return {
        "bonuses": _build_bonuses(sheet, privileged=privileged) if show_stats else [],
        "secrets": own_secret_entries(sheet) if privileged else [],
    }


def _build_face_details(
    sheet: CharacterSheet,
    request: Request | None,
    privileged: bool,
    access: int,
    shows_real_face: bool,
) -> dict[str, Any]:
    """Build the details that can identify the character behind a face."""
    return {
        # A real-face viewer on the friend list can see unveiled Gallery pictures (#4151).
        "viewer_is_friend": shows_real_face
        and (privileged or access >= 1 or _viewer_is_friend(sheet, request)),
        "current_residence": _build_current_residence(sheet) if shows_real_face else None,
        "looks": _build_looks(sheet) if shows_real_face else [],
    }


def _build_staff_edit(sheet: CharacterSheet) -> StaffEditFields:
    """The stored values behind the sheet, for staff edit mode (#3988).

    Reads the TRUE profile whatever face the character presents: staff edit
    the character, never a cover. A sheet with no profile yet reads blank.
    """
    profile = sheet.true_profile
    from world.magic.models import CharacterAura  # noqa: PLC0415

    aura = CharacterAura.objects.filter(character=sheet).first()
    special = {
        ProfileTextField.DESCRIPTION: sheet.additional_desc,
        ProfileTextField.GLIMPSE: aura.glimpse_story if aura else "",
    }
    prose = {
        field: special[field] if field in special else (getattr(profile, field) if profile else "")
        for field in ProfileTextField.values
    }
    return StaffEditFields(
        prose=prose,
        name=sheet.character.db_key,
        ic_birth_year=sheet.ic_birth_year,
        true_height_inches=sheet.true_height_inches,
        weight_pounds=sheet.weight_pounds,
        vocation=sheet.vocation,
        social_rank=sheet.social_rank,
        build=sheet.build_id,
        gender=sheet.gender_id,
        pronouns=sheet.pronouns_id,
        species=sheet.species_id,
        heritage=profile.heritage_id if profile else None,
        origin_realm=profile.origin_realm_id if profile else None,
        family=profile.family_id if profile else None,
        tarot_card=profile.tarot_card_id if profile else None,
        tarot_reversed=bool(profile and profile.tarot_reversed),
        rows=_build_staff_rows(sheet),
    )


def _staff_skill_ratings(sheet: CharacterSheet) -> dict[int, int]:
    """Skill pk to stored rating, read from the character's trait handler (#5010)."""
    ratings = sheet.character.traits.get_traits_by_type(TraitType.SKILL)
    by_trait = {row.trait_id: row.value for row in ratings.values()}
    return {skill.pk: by_trait[skill.pk] for skill in Skill.objects.filter(pk__in=list(by_trait))}


def _build_staff_rows(sheet: CharacterSheet) -> StaffEditRows:
    """The CG rows the sheet holds, by id (#4221). Staff only, so a few plain queries."""
    from world.character_creation.sheet_writers import creation_beginnings  # noqa: PLC0415
    from world.classes.models import CharacterClassLevel  # noqa: PLC0415
    from world.forms.models import CharacterFormValue, FormMarking, FormType  # noqa: PLC0415
    from world.progression.models import CharacterPathHistory  # noqa: PLC0415
    from world.traits.models import CharacterTraitValue, TraitType  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415
    from world.worship.models import WorshipDeclaration  # noqa: PLC0415

    stats = dict(
        CharacterTraitValue.objects.filter(
            character=sheet, trait__trait_type=TraitType.STAT
        ).values_list("trait_id", "value")
    )
    held = CharacterDistinction.objects.filter(character=sheet).select_related("distinction")
    true_values = CharacterFormValue.objects.filter(
        form__character=sheet, form__form_type=FormType.TRUE
    ).values_list("trait_id", "option_id")
    markings = FormMarking.objects.filter(
        form__character=sheet, form__form_type=FormType.TRUE
    ).order_by("pk")
    path_row = CharacterPathHistory.objects.filter(character=sheet).order_by("-pk").first()
    level_row = CharacterClassLevel.objects.filter(character=sheet, is_primary=True).first()
    worship = WorshipDeclaration.objects.filter(character_sheet=sheet).first()
    beginnings = creation_beginnings(sheet)
    return StaffEditRows(
        stats=stats,
        skills=_staff_skill_ratings(sheet),
        specializations=dict(
            CharacterSpecializationValue.objects.filter(character=sheet).values_list(
                "specialization_id", "value"
            )
        ),
        distinctions=[
            StaffHeldDistinction(
                id=row.pk,
                distinction=row.distinction_id,
                name=row.distinction.name,
                rank=row.rank,
                max_rank=row.distinction.max_rank,
            )
            for row in held
        ],
        form=dict(true_values),
        markings=[
            StaffMarking(id=m.pk, name=m.name, body_region=m.body_region, kind=m.kind)
            for m in markings
        ],
        beginnings=beginnings.pk if beginnings else None,
        path=path_row.path_id if path_row else None,
        class_level=level_row.level if level_row else None,
        public_being=worship.public_being_id if worship else None,
        secret_being=worship.secret_being_id if worship else None,
        has_vitals=CharacterVitals.objects.filter(character_sheet=sheet).exists(),
        has_gift=CharacterGift.objects.filter(character=sheet).exists(),
        has_aura=CharacterAura.objects.filter(character=sheet).exists(),
        **_staff_estate_rows(sheet),
        **_staff_group_rows(sheet),
    )


def _staff_estate_rows(sheet: CharacterSheet) -> dict[str, Any]:
    """The kin node, open residences, granted houses and organization opinions (#4226)."""
    from django.db.models import Q  # noqa: PLC0415
    from django.utils import timezone  # noqa: PLC0415

    from world.buildings.models import Building  # noqa: PLC0415
    from world.locations.models import LocationTenancy  # noqa: PLC0415
    from world.roster.models import Kinsperson  # noqa: PLC0415
    from world.societies.models import OrganizationReputation  # noqa: PLC0415

    node = Kinsperson.objects.filter(sheet=sheet).select_related("family").first()
    from world.scenes.constants import PersonaType  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    # What CG grants is held by the character as themselves; a sheet missing its
    # PRIMARY persona shows empty rows rather than failing the whole payload.
    persona = Persona.objects.filter(
        character_sheet=sheet, persona_type=PersonaType.PRIMARY
    ).first()
    tenancies = (
        LocationTenancy.objects.filter(tenant_persona=persona, room_profile__isnull=False)
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=timezone.now()))
        .select_related("room_profile__objectdb")
        .order_by("pk")
        if persona is not None
        else []
    )
    buildings = (
        Building.objects.filter(owner_persona=persona, property_granted_at__isnull=False)
        .select_related("area")
        .order_by("pk")
        if persona is not None
        else []
    )
    reputations = (
        OrganizationReputation.objects.filter(persona=persona)
        .select_related("organization")
        .order_by("organization__name")
        if persona is not None
        else []
    )
    return {
        "kin_node": (
            StaffOptionRow(
                id=node.pk,
                name=f"{node.name} ({node.family.name})" if node.family else node.name,
            )
            if node is not None
            else None
        ),
        "residences": [
            StaffOptionRow(id=row.room_profile.pk, name=row.room_profile.objectdb.db_key)
            for row in tenancies
        ],
        "properties": [StaffOptionRow(id=b.pk, name=b.area.name) for b in buildings],
        "reputations": [
            StaffReputationRow(
                organization=row.organization_id, name=row.organization.name, value=row.value
            )
            for row in reputations
        ],
    }


#: The cover-bio fields a guise carries, in the order the editor shows them.
GUISE_FIELDS = ("concept", "quote", "background")


def _staff_group_rows(sheet: CharacterSheet) -> dict[str, Any]:
    """Faces, titles, ties, covenant roles and mentor bonds, for piece E (#4229)."""
    from django.db.models import Q  # noqa: PLC0415

    from world.achievements.models import PersonaTitle  # noqa: PLC0415
    from world.covenants.mentorship import mentor_band_problem  # noqa: PLC0415
    from world.covenants.models import CharacterCovenantRole, MentorBond  # noqa: PLC0415
    from world.relationships.models import (  # noqa: PLC0415
        CharacterRelationship,
        RelationshipLabel,
    )
    from world.scenes.constants import PersonaType  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.societies.houses.models import Title  # noqa: PLC0415

    def true_names(ids: set[int]) -> dict[int, str]:
        # Staff see who a character is, never the mask they wear now.
        return dict(
            Persona.objects.filter(
                character_sheet_id__in=ids, persona_type=PersonaType.PRIMARY
            ).values_list("character_sheet_id", "name")
        )

    faces = (
        Persona.objects.filter(character_sheet=sheet, is_system=False)
        .exclude(persona_type=PersonaType.PRIMARY)
        .select_related("profile")
        .order_by("pk")
    )
    titles = (
        PersonaTitle.objects.filter(persona__character_sheet=sheet)
        .select_related("persona", "reward", "legend_entry")
        .order_by("persona_id", "pk")
    )
    # The ties staff edit are the ones between the characters' own faces (#5403).
    sides = list(
        CharacterRelationship.objects.filter(
            Q(source=sheet, target__isnull=False) | Q(target=sheet),
            source_persona__persona_type=PersonaType.PRIMARY,
            target_persona__persona_type=PersonaType.PRIMARY,
        ).order_by("pk")
    )
    open_labels: dict[int, list[Any]] = {}
    for label in (
        RelationshipLabel.objects.filter(relationship__in=sides, ended_at__isnull=True)
        .select_related("type")
        .order_by("since")
    ):
        open_labels.setdefault(label.relationship_id, []).append(label)
    others = sorted(
        {side.target_id if side.source_id == sheet.pk else side.source_id for side in sides}
    )
    names = true_names(set(others))
    roles = (
        CharacterCovenantRole.objects.filter(character_sheet=sheet, left_at__isnull=True)
        .select_related("covenant", "covenant_role", "rank")
        .order_by("covenant__name")
    )
    bonds = (
        MentorBond.objects.active()
        .filter(Q(mentor_sheet=sheet) | Q(sidekick_sheet=sheet))
        .select_related("covenant", "mentor_sheet", "sidekick_sheet")
        .order_by("pk")
    )
    bond_names = true_names(
        {b.sidekick_sheet_id if b.mentor_sheet_id == sheet.pk else b.mentor_sheet_id for b in bonds}
    )
    return {
        "personas": [
            StaffPersonaRow(
                id=face.pk,
                name=face.name,
                persona_type=face.persona_type,
                guise={
                    field: getattr(face.profile, field) if face.profile else ""
                    for field in GUISE_FIELDS
                },
            )
            for face in faces
        ],
        "titles": [
            StaffTitleRow(
                id=title.pk,
                name=title.display_name,
                persona=title.persona_id,
                persona_name=title.persona.name,
            )
            for title in titles
        ],
        "noble_titles": [
            StaffOptionRow(id=title.pk, name=title.name or title.get_tier_display())
            for title in Title.objects.filter(holder__sheet=sheet).order_by("pk")
        ],
        "ties": [
            StaffTieRow(
                other=other,
                other_name=names.get(other, ""),
                toward=_staff_tie_side(sides, open_labels, source=sheet.pk, target=other),
                back=_staff_tie_side(sides, open_labels, source=other, target=sheet.pk),
            )
            for other in others
        ],
        "covenant_roles": [
            StaffCovenantRoleRow(
                id=row.pk,
                covenant=row.covenant_id,
                covenant_name=row.covenant.name,
                role=row.covenant_role_id,
                role_name=row.covenant_role.name,
                rank=row.rank_id,
                rank_name=row.rank.name,
                standing=row.standing,
                engaged=row.engaged,
                is_secondary=row.is_secondary,
            )
            for row in roles
        ],
        "mentor_bonds": [
            StaffMentorBondRow(
                id=bond.pk,
                covenant_name=bond.covenant.name,
                other_name=bond_names.get(
                    bond.sidekick_sheet_id
                    if bond.mentor_sheet_id == sheet.pk
                    else bond.mentor_sheet_id,
                    "",
                ),
                as_mentor=bond.mentor_sheet_id == sheet.pk,
                warning=mentor_band_problem(
                    covenant=bond.covenant,
                    mentor_sheet=bond.mentor_sheet,
                    sidekick_sheet=bond.sidekick_sheet,
                ),
            )
            for bond in bonds
        ],
    }


def _staff_tie_side(
    sides: list[Any], open_labels: dict[int, list[Any]], *, source: int, target: int
) -> StaffTieSideRow | None:
    side = next((s for s in sides if s.source_id == source and s.target_id == target), None)
    if side is None:
        return None
    return StaffTieSideRow(
        id=side.pk,
        tier=side.tier,
        summary=side.summary,
        labels=[
            StaffTieLabelRow(
                id=label.pk,
                type=label.type_id,
                name=label.type.name,
                awareness=label.awareness,
                waiting=label.staff_seeded and label.declared_by_tenure_id is None,
            )
            for label in open_labels.get(side.pk, [])
        ],
    )


class StaffEditSerializer(serializers.Serializer):
    """Input for ``PATCH /api/character-sheets/{id}/staff-edit/`` (#3988).

    Any subset of the prose, identity scalars and identity choices; a field
    outside the list is refused rather than ignored, so a typo never reads as
    a save. Choices arrive as primary keys and leave ``validated_data`` as
    model instances (or None to clear).
    """

    description = serializers.CharField(allow_blank=True, required=False)
    background = serializers.CharField(allow_blank=True, required=False)
    concept = serializers.CharField(allow_blank=True, required=False, max_length=255)
    real_concept = serializers.CharField(allow_blank=True, required=False, max_length=255)
    quote = serializers.CharField(allow_blank=True, required=False)
    obituary = serializers.CharField(allow_blank=True, required=False)
    glimpse = serializers.CharField(allow_blank=True, required=False)
    name = serializers.CharField(required=False, max_length=255)
    ic_birth_year = serializers.IntegerField(required=False, allow_null=True)
    true_height_inches = serializers.IntegerField(
        required=False, allow_null=True, min_value=12, max_value=600
    )
    weight_pounds = serializers.IntegerField(
        required=False, allow_null=True, min_value=0, max_value=32767
    )
    vocation = serializers.CharField(allow_blank=True, required=False, max_length=255)
    social_rank = serializers.IntegerField(required=False, min_value=1, max_value=20)
    build = serializers.PrimaryKeyRelatedField(
        queryset=Build.objects.all(), required=False, allow_null=True
    )
    gender = serializers.PrimaryKeyRelatedField(
        queryset=Gender.objects.all(), required=False, allow_null=True
    )
    pronouns = serializers.PrimaryKeyRelatedField(
        queryset=Pronouns.objects.all(), required=False, allow_null=True
    )
    species = serializers.PrimaryKeyRelatedField(
        queryset=Species.objects.all(), required=False, allow_null=True
    )
    heritage = serializers.PrimaryKeyRelatedField(
        queryset=Heritage.objects.all(), required=False, allow_null=True
    )
    origin_realm = serializers.PrimaryKeyRelatedField(
        queryset=Realm.objects.all(), required=False, allow_null=True
    )
    family = serializers.PrimaryKeyRelatedField(
        queryset=Family.objects.all(), required=False, allow_null=True
    )
    tarot_card = serializers.PrimaryKeyRelatedField(
        queryset=TarotCard.objects.all(), required=False, allow_null=True
    )
    tarot_reversed = serializers.BooleanField(required=False)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        unknown = set(self.initial_data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError(
                dict.fromkeys(sorted(unknown), "Staff edit mode does not edit this field.")
            )
        if not attrs:
            msg = "Nothing to change."
            raise serializers.ValidationError(msg)
        return attrs


class ProfileTextVersionSerializer(serializers.ModelSerializer):
    """One entry of a sheet's prose-history timeline (#2631).

    ``reasoning`` is the player's Reason: from the table update request that
    applied this version — the timeline's narrative caption. Era renders as
    the player-facing "Season N".
    """

    era_season_number = serializers.IntegerField(
        source="era.season_number", read_only=True, allow_null=True
    )
    era_display_name = serializers.CharField(
        source="era.display_name", read_only=True, allow_null=True
    )
    reasoning = serializers.SerializerMethodField()
    staff_edited = serializers.SerializerMethodField()
    ic_date_display = IcDateDisplayField(source="ic_date", allow_null=True)

    class Meta:
        model = ProfileTextVersion
        fields = [
            "id",
            "field",
            "text",
            "created_at",
            "ic_date",
            "ic_date_display",
            "era_season_number",
            "era_display_name",
            "reasoning",
            "staff_edited",
        ]
        read_only_fields = fields

    def get_reasoning(self, obj: ProfileTextVersion) -> str:
        """The applying request's player reasoning, via serializer context.

        The view builds ``reasoning_by_version`` in one query — never a
        prefetch onto the SharedMemoryModel instances (identity-map instances
        outlive the request; a stale prefetch cache would leak across views).
        """
        return self.context.get("reasoning_by_version", {}).get(obj.pk, "")

    def get_staff_edited(self, obj: ProfileTextVersion) -> bool:
        return obj.edited_by_id is not None


class HeritageSerializer(serializers.ModelSerializer):
    """A heritage, for staff edit mode's picker (#3988)."""

    class Meta:
        model = Heritage
        fields = ("id", "name")
        read_only_fields = fields


class MoodOptionSerializer(serializers.ModelSerializer):
    """A mood a look can be tagged with (#4151): what the picture shows, not a feeling."""

    class Meta:
        model = MoodOption
        fields = ("id", "name")
        read_only_fields = fields

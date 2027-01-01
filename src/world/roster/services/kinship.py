"""Kinship graph services (#2062): writers + viewer-aware derivation walks.

Every relationship readout is derived by walking typed facts — nothing like
"cousin" is ever stored. All reads are **viewer-aware**: a fact is visible
when it is on the public record, when the viewer has learned the secret
gating it, or when the caller passes the ``OMNISCIENT`` sentinel (staff).
``viewer=None`` is an anonymous knows-nothing viewer (public record only) —
web/telnet surfaces pass the viewing character's ``RosterEntry``.

Truth resolution: a public-but-false fact renders as fact to anyone who has
not learned the hidden truth; a knower sees the true fact and the false one
flagged ``believed_lie``. Renderers get both and choose presentation.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from world.roster.constants import (
    KIN_AT_A_REMOVE,
    DefinitionTier,
    MaritalStatus,
    MembershipBasis,
    MembershipEndReason,
    ParentageKind,
    RelationshipType,
)
from world.roster.models import (
    Family,
    FamilyMembership,
    KinSlotPool,
    Kinsperson,
    ParentageEdge,
    RosterEntry,
    Soul,
    SoulIncarnation,
    Union,
    UnionFace,
    UnionKind,
)

if TYPE_CHECKING:
    from world.character_creation.types import HeldPicks
    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Persona
    from world.secrets.models import Secret
    from world.societies.houses.services import TreeNames
    from world.societies.models import Organization


class KinshipServiceError(Exception):
    """A kinship-service refusal, carrying a player-safe message."""

    def __init__(self, message: str, *, user_message: str | None = None) -> None:
        super().__init__(message)
        self.user_message = user_message or message


# ---------------------------------------------------------------------------
# Visibility
# ---------------------------------------------------------------------------


# Staff/omniscient viewer sentinel: sees everything, including hidden facts
# with no secret at all (staff-only facts). ``viewer=None`` means an
# anonymous/knows-nothing viewer (mid-CG browsers): public record only.
OMNISCIENT = object()


def _viewer_knows(secret: Secret | None, viewer: object) -> bool:
    """Whether ``viewer`` has learned ``secret`` (explicit knowledge only).

    Deliberately does NOT give the secret's subject an implicit pass — a
    Misbegotten's own hidden parentage is unknown to them until a
    SecretKnowledge row says otherwise (``Secret.subject_aware`` gates the
    own-secrets shelf the same way).
    """
    from world.roster.models import RosterEntry  # noqa: PLC0415

    if secret is None or not isinstance(viewer, RosterEntry):
        return False
    from world.secrets.services import secret_known_to  # noqa: PLC0415

    return secret_known_to(secret, viewer)


def fact_visible(fact: object, viewer: object) -> bool:
    """Whether a truth-carrying row (edge/union/incarnation) is visible.

    ``viewer`` is a RosterEntry, ``None`` (anonymous — public record only),
    or the ``OMNISCIENT`` sentinel (staff — everything).
    """
    if viewer is OMNISCIENT:
        return True
    if isinstance(fact, Union) and not _union_read_by(
        fact, None if viewer is None else viewer.character_sheet
    ):
        return False
    if fact.is_public_record:
        return True
    return _viewer_knows(fact.secret, viewer)


def _face_linked(face: Persona, viewer_sheet: CharacterSheet) -> bool:
    """Whether the viewer knows who wears ``face``: their own, or one they have found out."""
    from world.scenes.services import same_face_for  # noqa: PLC0415

    if face.character_sheet_id == viewer_sheet.pk:
        return True
    return same_face_for(viewer_sheet, face, face.character_sheet.primary_persona)


def union_faces_known(union: Union, viewer_sheet: CharacterSheet | None) -> bool:
    """Whether ``viewer_sheet`` knows who is behind every face of a union (#5403).

    What a surface that names the two characters or their houses asks. A spouse who has
    not found out who wears the other face is answered no, the same as a stranger.
    """
    if not union.made_under_faces:
        return True
    if viewer_sheet is None:
        return False
    faces = [row.persona for row in union.cached_faces]
    return bool(faces) and all(
        face is not None and _face_linked(face, viewer_sheet) for face in faces
    )


def _union_read_by(union: Union, viewer_sheet: CharacterSheet | None) -> bool:
    """Whether the union is read at all: by the two, or by someone who knows every face.

    A removed face leaves it unread, since nothing says which spouse it stood for.
    """
    if union_faces_known(union, viewer_sheet):
        return True
    if viewer_sheet is None:
        return False
    faces = [row.persona for row in union.cached_faces]
    if any(face is None for face in faces):
        return False
    return any(face.character_sheet_id == viewer_sheet.pk for face in faces)


def faces_standing_in(union: Union, viewer: object) -> dict[int, UnionFace]:
    """``{sheet pk: face row}`` for each spouse ``viewer`` reads only as the face (#5403).

    Nothing about the character behind such a face is read through this union: not their
    name, node, sheet or marital status. Empty for staff and for a union under no face.
    """
    if viewer is OMNISCIENT or viewer is None or not union.made_under_faces:
        return {}
    viewer_sheet = viewer.character_sheet
    return {
        row.persona.character_sheet_id: row
        for row in union.cached_faces
        if row.persona is not None and not _face_linked(row.persona, viewer_sheet)
    }


@transaction.atomic
def record_union_faces(union: Union, faces: list[Persona], *, new_union: bool) -> None:
    """Keep the faces a wedding named, when one of them is not its wearer's own (#5403).

    A wedding under both own faces opens the record, whatever it was before. A rite under a
    face between two already openly married hides nothing.
    """
    from world.scenes.constants import PersonaType  # noqa: PLC0415

    open_rite = all(
        face.persona_type == PersonaType.PRIMARY and not face.is_fake_name for face in faces
    )
    if open_rite:
        if union.made_under_faces:
            for row in union.cached_faces:
                row.delete()
            union.made_under_faces = False
            union.save(update_fields=["made_under_faces"])
        return
    if not new_union:
        return
    union.made_under_faces = True
    union.save(update_fields=["made_under_faces"])
    for face in faces:
        UnionFace.objects.create(union=union, persona=face, face_name=face.name)


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------


def create_person(  # noqa: PLR0913 — keyword-only; each arg is a distinct node field
    *,
    name: str = "",
    tier: str = DefinitionTier.NAME_ONLY,
    sheet: CharacterSheet | None = None,
    family: Family | None = None,
    description: str = "",
    age: int | None = None,
    gender: object | None = None,
    is_deceased: bool = False,
    created_by: object | None = None,
) -> Kinsperson:
    """Create a Kinsperson node; sheet-bound nodes derive tier from the sheet."""
    if sheet is not None and tier in (DefinitionTier.NAME_ONLY, DefinitionTier.FUNCTIONARY):
        tier = DefinitionTier.SHEETED
    person = Kinsperson.objects.create(
        name=name,
        definition_tier=tier,
        sheet=sheet,
        family=family,
        description=description,
        age=age,
        gender=gender,
        is_deceased=is_deceased,
        created_by=created_by,
    )
    if family is not None:
        FamilyMembership.objects.create(
            kinsperson=person,
            family=family,
            basis=MembershipBasis.BORN,
            started_at=timezone.now(),
        )
    return person


def _mint_hidden_secret(
    *,
    about: Kinsperson,
    fallback: Kinsperson | None,
    content: str,
    level: int,
) -> Secret | None:
    """Mint the Secret gating a hidden kinship fact, when a sheet exists to anchor it.

    The subject is the sheet-bound party the fact is about (child first for
    parentage). The secret starts ``subject_aware=False`` — hidden kinship
    truths are unknown even to their subject until discovery grants
    knowledge. No sheet on either side → no secret → the fact is staff-only.
    """
    from world.secrets.constants import SecretProvenance  # noqa: PLC0415
    from world.secrets.services import author_secret  # noqa: PLC0415

    subject_sheet = about.sheet or (fallback.sheet if fallback is not None else None)
    if subject_sheet is None:
        return None
    secret = author_secret(
        subject_sheet=subject_sheet,
        provenance=SecretProvenance.GM_AUTHORED,
        level=level,
        content=content,
    )
    secret.subject_aware = False
    secret.save(update_fields=["subject_aware"])
    return secret


@transaction.atomic
def record_parentage(  # noqa: PLR0913 — keyword-only; each arg is a distinct edge field
    *,
    child: Kinsperson,
    parent: Kinsperson,
    kind: str = ParentageKind.BIOLOGICAL,
    is_public_record: bool = True,
    is_true: bool = True,
    born_within_union: Union | None = None,
    secret: Secret | None = None,
    secret_content: str = "",
    secret_level: int | None = None,
) -> ParentageEdge:
    """Record a typed parent→child edge.

    Hidden edges (``is_public_record=False``) anchor a Secret: pass one, or
    let this mint a GM-authored, subject-unaware one (``secret_content`` /
    ``secret_level``). Hidden with no sheet on either side stays staff-only.
    """
    if child.pk == parent.pk:
        msg = "a person cannot be their own parent"
        raise KinshipServiceError(msg, user_message="A person cannot be their own parent.")
    if not is_public_record and secret is None and secret_content:
        from world.secrets.constants import SecretLevel  # noqa: PLC0415

        secret = _mint_hidden_secret(
            about=child,
            fallback=parent,
            content=secret_content,
            level=secret_level or SecretLevel.UNCOMMON_KNOWLEDGE,
        )
    return ParentageEdge.objects.create(
        child=child,
        parent=parent,
        kind=kind,
        is_public_record=is_public_record,
        is_true=is_true,
        born_within_union=born_within_union,
        secret=secret,
    )


@transaction.atomic
def record_union(  # noqa: PLR0913 — keyword-only
    *,
    kind: UnionKind,
    members: list[Kinsperson],
    started_at: object | None = None,
    is_public_record: bool = True,
    is_true: bool = True,
    secret: Secret | None = None,
) -> Union:
    """Record a union between two or more people; a marriage between exactly two.

    Marriages are one to one (ApostateCD, 2026-10-14): polycules exist in play
    as relationships and as non-wedlock unions, but a wedlock-conferring union
    never holds a third member. ``MARRIAGE_MEMBERS`` is the whole of that rule.
    """
    min_members = 2
    if len(members) < min_members:
        msg = f"a union needs at least {min_members} members, got {len(members)}"
        raise KinshipServiceError(msg, user_message="A union needs at least two members.")
    if kind.confers_wedlock and len(members) != MARRIAGE_MEMBERS:
        msg = f"a marriage is between two people, got {len(members)}"
        raise KinshipServiceError(msg, user_message=MARRIAGE_IS_TWO_MESSAGE)
    union = Union.objects.create(
        kind=kind,
        started_at=started_at,
        is_public_record=is_public_record,
        is_true=is_true,
        secret=secret,
    )
    union.members.set(members)
    return union


def end_union(union: Union, *, ended_at: object | None = None) -> Union:
    """Close a living union — the first writer for ``Union.ended_at`` (#2358).

    ``Union.ended_at`` has existed since #2062 with no caller; divorce
    (``world.societies.houses.pact_services.initiate_divorce``) is the first.
    Idempotent: an already-ended union is returned unchanged.
    """
    if union.ended_at is not None:
        return union
    union.ended_at = ended_at or timezone.now()
    union.save(update_fields=["ended_at"])
    return union


def separate_union(union: Union, *, separated_at: object | None = None) -> Union:
    """Mark a living union's members as living apart (#4870, slice 8 of #4813).

    The union stands in law: ``ended_at`` stays null, marital status still reads married;
    only ``separated_at`` is set. Character creation wrote it for a separated spouse until
    kin rows left creation (ADR-5102-A); a player's own family, built after creation
    (#5103), is its next writer. Idempotent, like ``end_union``.
    """
    if union.separated_at is not None:
        return union
    union.separated_at = separated_at or timezone.now()
    union.save(update_fields=["separated_at"])
    return union


def betrothal_union_kind() -> UnionKind:
    """The ``UnionKind`` a betrothal is recorded under (#4870): the universal row marked
    ``is_betrothal``, else any realm's. Refuses when none exists, the way
    ``wedlock_union_kind`` refuses without a law of marriage, so a caller that seats a
    betrothed on a game with no such row logs and skips."""
    kind = (
        UnionKind.objects.filter(is_betrothal=True, realm__isnull=True).first()
        or UnionKind.objects.filter(is_betrothal=True).first()
    )
    if kind is None:
        msg = "no betrothal UnionKind exists"
        raise KinshipServiceError(
            msg, user_message="No custom of betrothal exists to promise under."
        )
    return kind


def wedlock_union_kind() -> UnionKind:
    """The ``UnionKind`` a wedding marries under: the universal wedlock kind, else any.

    One lookup for every marriage writer (#4232): the wedding rite with and
    without a betrothal, and the admin Spouses section's default. Refuses when
    no kind confers wedlock, with the message the wedding has always given.
    """
    kind = (
        UnionKind.objects.filter(confers_wedlock=True, realm__isnull=True).first()
        or UnionKind.objects.filter(confers_wedlock=True).first()
    )
    if kind is None:
        msg = "no wedlock-conferring UnionKind exists"
        raise KinshipServiceError(msg, user_message="No law of marriage exists to wed under.")
    return kind


def open_wedlock_union_among(members: list[Kinsperson]) -> Union | None:
    """The open wedlock union every one of ``members`` belongs to, if there is one."""
    unions = Union.objects.filter(ended_at__isnull=True, kind__confers_wedlock=True)
    for member in members:
        unions = unions.filter(members=member)
    return unions.first()


def binding_marriage_of(person: Kinsperson) -> Union | None:
    """The open marriage that still binds ``person``, if any (#4232 ruling).

    Marriages are one to one. A marriage ends by death or by dissolution, and
    only then may either party marry again; the ended union stays on the
    record. Death is the truth, not the belief: a spouse the world believes
    dead still binds while they live, so a plot that wants the widow free to
    remarry has staff end the marriage on the record (the admin's end date).
    A real death needs no writer to end the union: the record keeps it, and
    the status reads Widowed off it.
    """
    unions = person.unions.filter(ended_at__isnull=True, kind__confers_wedlock=True).select_related(
        "kind"
    )
    for union in unions:
        if any(not m.is_deceased for m in union.members.all() if m.pk != person.pk):
            return union
    return None


#: Marriages are one to one (ApostateCD, 2026-10-14): a wedlock union holds exactly two.
MARRIAGE_MEMBERS = 2
MARRIAGE_IS_TWO_MESSAGE = "A marriage is between two people."


def already_married_message(person: Kinsperson, *, name: str = "") -> str:
    """The refusal a wedding or the admin gives for a person a marriage still binds.

    ``name`` is the face a wedding named them by (#5403).
    """
    return f"{name or person.display_name} is already married; that marriage must end first."


@transaction.atomic
def record_marriage(
    members: list[Kinsperson],
    *,
    started_at: object | None = None,
    shown: dict[int, str] | None = None,
) -> Union:
    """Marry ``members`` under the realm's wedlock kind (#4232).

    What a wedding records when no betrothal stands between the honorees: the
    union and nothing else. No pact, no prestige, no change of family or name.
    A pair who already share an open wedlock union get that union back, so a
    second wedding between the same people records nothing new; a member whom
    another marriage still binds (``binding_marriage_of``) is refused, since a
    marriage must end before either party marries again (ruling on #4232).
    """
    if len(members) != MARRIAGE_MEMBERS:
        msg = f"a marriage is between two people, got {len(members)}"
        raise KinshipServiceError(msg, user_message=MARRIAGE_IS_TWO_MESSAGE)
    existing = open_wedlock_union_among(members)
    if existing is not None:
        return existing
    for member in members:
        if binding_marriage_of(member) is not None:
            msg = already_married_message(member, name=(shown or {}).get(member.pk, ""))
            raise KinshipServiceError(msg, user_message=msg)
    return record_union(kind=wedlock_union_kind(), members=members, started_at=started_at)


@transaction.atomic
def record_incarnation(  # noqa: PLR0913 — keyword-only
    *,
    soul: Soul | None,
    kinsperson: Kinsperson,
    sequence: int | None = None,
    is_public_record: bool = False,
    is_true: bool = True,
    secret: Secret | None = None,
    secret_content: str = "",
) -> SoulIncarnation:
    """Add a life to a soul's chain (minting the soul when None).

    ``sequence`` defaults to appending after the chain's latest life.
    """
    if soul is None:
        soul = Soul.objects.create()
    if sequence is None:
        last = soul.incarnations.order_by("-sequence").first()
        sequence = (last.sequence + 1) if last is not None else 1
    if not is_public_record and secret is None and secret_content:
        from world.secrets.constants import SecretLevel  # noqa: PLC0415

        secret = _mint_hidden_secret(
            about=kinsperson,
            fallback=None,
            content=secret_content,
            level=SecretLevel.UNCOMMON_KNOWLEDGE,
        )
    return SoulIncarnation.objects.create(
        soul=soul,
        kinsperson=kinsperson,
        sequence=sequence,
        is_public_record=is_public_record,
        is_true=is_true,
        secret=secret,
    )


@transaction.atomic
def add_membership(
    *,
    kinsperson: Kinsperson,
    family: Family,
    basis: str,
    is_primary: bool = True,
) -> FamilyMembership:
    """Add a family membership claim; primary claims update the surname denorm."""
    membership = FamilyMembership.objects.create(
        kinsperson=kinsperson,
        family=family,
        basis=basis,
        is_primary=is_primary,
        started_at=timezone.now(),
    )
    if is_primary:
        FamilyMembership.objects.filter(
            kinsperson=kinsperson, is_primary=True, ended_at__isnull=True
        ).exclude(pk=membership.pk).update_with_reason(
            reason="issue #3817: intentional atomic write",
            is_primary=False,
        )
        kinsperson.family = family
        kinsperson.save(update_fields=["family"])
        _resync_name_aliases(kinsperson)
    return membership


@transaction.atomic
def end_membership(
    *,
    membership: FamilyMembership,
    reason: str = MembershipEndReason.RENOUNCED,
) -> FamilyMembership:
    """End a membership claim; clears the surname denorm when it was primary."""
    membership.ended_at = timezone.now()
    membership.end_reason = reason
    membership.save(update_fields=["ended_at", "end_reason"])
    person = membership.kinsperson
    if membership.is_primary and person.family_id == membership.family_id:
        person.family = None
        person.save(update_fields=["family"])
        _resync_name_aliases(person)
    return membership


def _resync_name_aliases(person: Kinsperson) -> None:
    """Re-derive the character object's name aliases after a surname change.

    Explicit call, not a signal (ADR-0009). Function-local import: houses
    services import this module for ``add_membership``, so the naming layer
    can't be imported at module level without a cycle.
    """
    from world.societies.houses.services import sync_name_aliases  # noqa: PLC0415

    sync_name_aliases(person)


@transaction.atomic
def mint_from_pool(
    pool: KinSlotPool, *, name: str = "", created_by: object | None = None
) -> Kinsperson:
    """Mint an appable child node from a slot pool, decrementing capacity.

    The minted node carries pre-authored parentage edges to the pool's
    parents and the pool's constraints; CG finalization then binds the
    claimant's sheet via ``claim_appable_node``.
    """
    locked = KinSlotPool.objects.select_for_update().get(pk=pool.pk)
    if locked.count_remaining <= 0:
        msg = f"pool {pool.pk} is exhausted"
        raise KinshipServiceError(msg, user_message="No positions remain in that pool.")
    locked.count_remaining -= 1
    locked.save(update_fields=["count_remaining"])

    person = Kinsperson.objects.create(
        name=name,
        definition_tier=DefinitionTier.NAME_ONLY,
        family=locked.family,
        age_min=locked.age_min,
        age_max=locked.age_max,
        is_appable=True,
        created_by=created_by,
    )
    person.allowed_genders.set(locked.allowed_genders.all())
    FamilyMembership.objects.create(
        kinsperson=person,
        family=locked.family,
        basis=MembershipBasis.BORN,
        started_at=timezone.now(),
    )
    for parent in locked.parents.all():
        ParentageEdge.objects.create(child=person, parent=parent)
    return person


def _check_slot_constraints(node: Kinsperson, sheet: CharacterSheet) -> None:
    """Refuse a claim whose sheet violates the slot's authored constraints."""
    sheet_age = sheet.apparent_age
    if node.age_min is not None and sheet_age < node.age_min:
        msg = f"sheet age {sheet_age} below slot minimum {node.age_min}"
        raise KinshipServiceError(msg, user_message="Your age is below this position's range.")
    if node.age_max is not None and sheet_age > node.age_max:
        msg = f"sheet age {sheet_age} above slot maximum {node.age_max}"
        raise KinshipServiceError(msg, user_message="Your age is above this position's range.")
    allowed = list(node.allowed_genders.all())
    if allowed and sheet.gender not in allowed:
        msg = "sheet gender not in slot's allowed set"
        raise KinshipServiceError(
            msg, user_message="This position is constrained to a different gender."
        )


#: Read when a slot is taken: at finalize here, and while an application is written
#: (``character_creation.holds``, #6162).
POSITION_CLAIMED_MESSAGE = "That position was already claimed."


@transaction.atomic
def claim_appable_node(*, node: Kinsperson, sheet: CharacterSheet) -> Kinsperson:
    """Bind a finalizing OC's sheet to an appable node (CG claim).

    Constraint-checked; the node keeps its pre-authored edges (the claimant
    inherits a living tree). Name-locked slots keep their name.
    """
    if not node.is_appable:
        msg = f"node {node.pk} is not appable"
        raise KinshipServiceError(msg, user_message="That position is not open for claiming.")
    if node.sheet_id is not None:
        msg = f"node {node.pk} already claimed"
        raise KinshipServiceError(msg, user_message=POSITION_CLAIMED_MESSAGE)
    _check_slot_constraints(node, sheet)
    node.sheet = sheet
    node.definition_tier = DefinitionTier.PC
    node.is_appable = False
    if not node.name_locked:
        node.name = ""
    node.save(update_fields=["sheet", "definition_tier", "is_appable", "name"])
    return node


def ensure_node_for_sheet(sheet: CharacterSheet, *, family: Family | None = None) -> Kinsperson:
    """Get-or-create the Kinsperson for a sheet (self-serve CG path)."""
    existing = Kinsperson.objects.filter(sheet=sheet).first()
    if existing is not None:
        return existing
    return create_person(tier=DefinitionTier.PC, sheet=sheet, family=family)


@transaction.atomic
def define_deferred(  # noqa: PLR0913 — keyword-only
    *,
    actor_sheet: CharacterSheet,
    node: Kinsperson,
    name: str,
    description: str = "",
    age: int | None = None,
    gender: object | None = None,
) -> Kinsperson:
    """Fill a deliberately-deferred position (post-CG, holder-only).

    Only the sheet recorded as ``deferred_definer`` may define it; the
    immersion judgment ("would everyone have already known this") is the
    review step wrapping this call — the service enforces only the holder
    gate and one-shot consumption.
    """
    if node.deferred_definer_id != actor_sheet.pk:
        msg = f"sheet {actor_sheet.pk} may not define node {node.pk}"
        raise KinshipServiceError(
            msg, user_message="You are not the holder of that deferred position."
        )
    node.name = name
    node.description = description
    node.age = age
    if gender is not None:
        node.gender = gender
    node.deferred_definer = None
    node.save(update_fields=["name", "description", "age", "gender", "deferred_definer"])
    return node


# ---------------------------------------------------------------------------
# Derivation walks (viewer-aware)
# ---------------------------------------------------------------------------


def _visible_edges(q: Q, viewer: object) -> list[ParentageEdge]:
    edges = ParentageEdge.objects.filter(q).select_related("child", "parent", "secret")
    return [e for e in edges if fact_visible(e, viewer)]


@dataclass
class KinRecord:
    """Parentage and marriages around some people, read once (#5130).

    Labelling many people against one (every open seat against the head of its
    house) asks the same questions of the same relatives again and again. A
    walk handed a record reads it for anyone the record ``covers`` and asks the
    database for anyone it does not, so a record changes how many queries a
    walk makes and never what it answers. It holds what ``viewer`` may see and
    lives for one call: it is never kept on a model or between requests.
    """

    viewer: object
    covers: set[int] = field(default_factory=set)
    people: dict[int, Kinsperson] = field(default_factory=dict)
    parent_edges: dict[int, list[ParentageEdge]] = field(default_factory=dict)
    child_edges: dict[int, list[ParentageEdge]] = field(default_factory=dict)
    spouses: dict[int, list[Kinsperson]] = field(default_factory=dict)
    incarnation_chains: dict[int, list[SoulIncarnation]] = field(default_factory=dict)

    def holds(self, ids: Iterable[int], viewer: object) -> bool:
        """Whether every one of ``ids`` can be read here as ``viewer`` sees them."""
        return viewer is self.viewer and self.covers.issuperset(ids)


# How far out from its people a record reads. Three steps reaches everyone a
# label is drawn from: a cousin is a parent's sibling's child, and an in-law
# a sibling's spouse or a spouse's sibling.
_RECORD_HOPS = 3


def load_kin_record(people: Iterable[Kinsperson], viewer: object) -> KinRecord:
    """Read the parentage and marriages within ``_RECORD_HOPS`` of ``people``.

    A fixed handful of queries a step, however many people are asked about.
    """
    record = KinRecord(viewer=viewer)
    record.people.update({person.pk: person for person in people})
    frontier = set(record.people)
    for _ in range(_RECORD_HOPS):
        if not frontier:
            break
        met: set[int] = set()
        for pk in frontier:
            record.parent_edges[pk] = []
            record.child_edges[pk] = []
        # Each person is in one frontier only, so an edge is filed once per end.
        for edge in _visible_edges(Q(child_id__in=frontier) | Q(parent_id__in=frontier), viewer):
            if edge.child_id in frontier:
                record.parent_edges[edge.child_id].append(edge)
            if edge.parent_id in frontier:
                record.child_edges[edge.parent_id].append(edge)
            record.people[edge.child_id] = edge.child
            record.people[edge.parent_id] = edge.parent
            met.update((edge.child_id, edge.parent_id))
        met |= _record_spouses(record, frontier)
        record.covers |= frontier
        frontier = met - record.covers
    return record


def _record_spouses(record: KinRecord, frontier: set[int]) -> set[int]:
    """File the visible partners of ``frontier``'s open unions; the partners met."""
    membership = Union.members.through.objects
    union_ids = set(
        membership.filter(kinsperson_id__in=frontier).values_list("union_id", flat=True)
    )
    open_unions = Union.objects.filter(pk__in=union_ids, ended_at__isnull=True).select_related(
        "kind", "secret"
    )
    visible = {
        union.pk: faces_standing_in(union, record.viewer)
        for union in open_unions
        if fact_visible(union, record.viewer)
    }
    members: dict[int, list[int]] = defaultdict(list)
    for union_id, kinsperson_id in membership.filter(union_id__in=visible).values_list(
        "union_id", "kinsperson_id"
    ):
        members[union_id].append(kinsperson_id)
    partner_ids = {pk for ids in members.values() for pk in ids}
    record.people.update(_people_by_id(partner_ids - set(record.people)))
    for pk in frontier:
        record.spouses[pk] = [
            record.people[partner]
            for union_id, ids in members.items()
            if pk in ids and record.people[pk].sheet_id not in visible[union_id]
            for partner in ids
            if partner != pk and record.people[partner].sheet_id not in visible[union_id]
        ]
    return partner_ids


def _parent_edges(
    child_ids: Iterable[int], viewer: object, record: KinRecord | None
) -> list[ParentageEdge]:
    """Visible edges to the parents of ``child_ids``, foster ones included."""
    child_ids = set(child_ids)
    if record is not None and record.holds(child_ids, viewer):
        return [edge for pk in child_ids for edge in record.parent_edges[pk]]
    return _visible_edges(Q(child_id__in=child_ids), viewer)


def _child_edges(
    parent_ids: Iterable[int], viewer: object, record: KinRecord | None
) -> list[ParentageEdge]:
    """Visible edges to the children of ``parent_ids``, foster ones included."""
    parent_ids = set(parent_ids)
    if record is not None and record.holds(parent_ids, viewer):
        return [edge for pk in parent_ids for edge in record.child_edges[pk]]
    return _visible_edges(Q(parent_id__in=parent_ids), viewer)


def parents_of(
    person: Kinsperson,
    viewer: object,
    *,
    include_foster: bool = False,
    record: KinRecord | None = None,
) -> list[ParentageEdge]:
    """Visible parent edges of ``person`` (foster excluded from lineage by default)."""
    edges = _parent_edges([person.pk], viewer, record)
    if not include_foster:
        edges = [e for e in edges if e.kind != ParentageKind.FOSTER]
    return edges


def children_of(
    person: Kinsperson,
    viewer: object,
    *,
    include_foster: bool = False,
    record: KinRecord | None = None,
) -> list[ParentageEdge]:
    """Visible child edges of ``person``."""
    edges = _child_edges([person.pk], viewer, record)
    if not include_foster:
        edges = [e for e in edges if e.kind != ParentageKind.FOSTER]
    return edges


def viewer_sees_deceased(person: Kinsperson, viewer: object) -> bool:
    """Whether ``viewer`` is entitled to see ``person`` as dead (#3983).

    The one dead fold the tree and the marital status share: the truth for
    ``OMNISCIENT`` (staff), and otherwise the truth or the public belief, since
    a house can put it about that someone died and until the viewer knows
    better the world reads that way.
    """
    if viewer is OMNISCIENT:
        return person.is_deceased
    return person.is_deceased or person.believed_deceased


def unions_of(person: Kinsperson, viewer: object) -> list[Union]:
    """Visible unions ``person`` belongs to.

    A union ``viewer`` knows ``person`` in only as a face is not one of theirs (#5403).
    """
    unions = person.unions.select_related("kind", "secret")
    return [
        u
        for u in unions
        if fact_visible(u, viewer) and person.sheet_id not in faces_standing_in(u, viewer)
    ]


def spouses_of(
    person: Kinsperson, viewer: object, *, record: KinRecord | None = None
) -> list[Kinsperson]:
    """Visible union partners (active unions only)."""
    if record is not None and record.holds([person.pk], viewer):
        return record.spouses[person.pk]
    partners: list[Kinsperson] = []
    for union in unions_of(person, viewer):
        if union.ended_at is None:
            standing = faces_standing_in(union, viewer)
            partners.extend(
                m for m in union.members.all() if m.pk != person.pk and m.sheet_id not in standing
            )
    return partners


def spouse_faces_of(person: Kinsperson, viewer: object) -> list[str]:
    """The face names of partners ``viewer`` reads only as a face (active unions, #5403).

    ``spouses_of`` leaves these out; a surface that lists spouses prints both.
    """
    return [
        row.face_name
        for union in unions_of(person, viewer)
        if union.ended_at is None
        for sheet_id, row in faces_standing_in(union, viewer).items()
        if sheet_id != person.sheet_id
    ]


def marital_status_of(person: Kinsperson | None, viewer: object) -> MaritalStatus:
    """What ``person``'s marriages add up to, as ``viewer`` may see them (#4232).

    Only a union whose kind ``confers_wedlock`` is a marriage; a paramour or a
    consort kind is a union and not one. Precedence when the unions disagree:
    Married (an open union with a partner the viewer sees alive) over Widowed
    (an open union whose every partner the viewer sees dead) over Divorced (an
    ended union) over Single. A person with no node has no marriages.
    """
    if person is None:
        return MaritalStatus.SINGLE
    status = MaritalStatus.SINGLE
    for union in unions_of(person, viewer):
        if not union.kind.confers_wedlock:
            continue
        if union.ended_at is not None:
            status = max(status, MaritalStatus.DIVORCED, key=_MARITAL_PRECEDENCE.index)
            continue
        partners = [m for m in union.members.all() if m.pk != person.pk]
        # A partner known only as a face reads as living: a death is the character's (#5403).
        standing = faces_standing_in(union, viewer)
        if partners and all(
            p.sheet_id not in standing and viewer_sees_deceased(p, viewer) for p in partners
        ):
            status = max(status, MaritalStatus.WIDOWED, key=_MARITAL_PRECEDENCE.index)
        else:
            return MaritalStatus.MARRIED
    return status


#: Lowest to highest: the status a person reads is the highest any union earns.
_MARITAL_PRECEDENCE: tuple[MaritalStatus, ...] = (
    MaritalStatus.SINGLE,
    MaritalStatus.DIVORCED,
    MaritalStatus.WIDOWED,
    MaritalStatus.MARRIED,
)


def siblings_of(
    person: Kinsperson, viewer: object, *, record: KinRecord | None = None
) -> dict[int, str]:
    """Visible siblings: pk → full/half label, from shared visible parents."""
    my_parents = {e.parent_id for e in parents_of(person, viewer, record=record)}
    if not my_parents:
        return {}
    sibling_parents: dict[int, set[int]] = {}
    edges = _child_edges(my_parents, viewer, record)
    for edge in edges:
        if edge.child_id == person.pk or edge.kind == ParentageKind.FOSTER:
            continue
        sibling_parents.setdefault(edge.child_id, set()).add(edge.parent_id)
    if not sibling_parents:
        return {}
    # One batched fetch of every candidate's full visible parent set (no
    # per-sibling queries — see feedback_review_query_discipline).
    all_their_edges = _parent_edges(sibling_parents.keys(), viewer, record)
    their_parent_sets: dict[int, set[int]] = {}
    for edge in all_their_edges:
        if edge.kind != ParentageKind.FOSTER:
            their_parent_sets.setdefault(edge.child_id, set()).add(edge.parent_id)
    labels: dict[int, str] = {}
    for child_id, shared in sibling_parents.items():
        their_all = their_parent_sets.get(child_id, set())
        full = shared == my_parents and shared == their_all and len(my_parents) > 1
        labels[child_id] = RelationshipType.SIBLING if full else RelationshipType.HALF_SIBLING
    return labels


def _people_by_id(ids: set[int], record: KinRecord | None = None) -> dict[int, Kinsperson]:
    """Batch-fetch nodes (identity-map served for already-loaded rows)."""
    if record is not None and record.people.keys() >= ids:
        return {pk: record.people[pk] for pk in ids}
    return {p.pk: p for p in Kinsperson.objects.filter(pk__in=ids)}


def step_parents_of(
    person: Kinsperson, viewer: object, *, record: KinRecord | None = None
) -> list[Kinsperson]:
    """Derived step-parents: a parent's union partner with no parentage edge to person."""
    parent_edges = parents_of(person, viewer, include_foster=True, record=record)
    parent_ids = {e.parent_id for e in parent_edges}
    steps: list[Kinsperson] = []
    for parent_edge in parent_edges:
        steps.extend(
            partner
            for partner in spouses_of(parent_edge.parent, viewer, record=record)
            if partner.pk not in parent_ids and partner.pk != person.pk
        )
    return steps


def incarnation_chain_of(person: Kinsperson, viewer: object) -> list[SoulIncarnation]:
    """Visible lives sharing a soul with ``person`` — requires the viewer to see
    BOTH ``person``'s membership and the other life's membership (knowledge is
    per-life; an intermediate hidden life stays undiscovered)."""
    own = [
        inc
        for inc in person.incarnations.select_related("soul", "secret")
        if fact_visible(inc, viewer)
    ]
    chain: list[SoulIncarnation] = []
    for inc in own:
        others = inc.soul.incarnations.exclude(kinsperson=person).select_related(
            "kinsperson", "secret"
        )
        chain.extend(o for o in others if fact_visible(o, viewer))
    return chain


def _direct_parent_child_label(
    a: Kinsperson, b: Kinsperson, viewer: object, record: KinRecord | None
) -> str | None:
    """PARENT/CHILD (foster labeled distinctly) if ``b`` is a's direct parent or child."""
    for edge in parents_of(a, viewer, include_foster=True, record=record):
        if edge.parent_id == b.pk:
            return (
                RelationshipType.FOSTER_PARENT
                if edge.kind == ParentageKind.FOSTER
                else RelationshipType.PARENT
            )
    for edge in children_of(a, viewer, include_foster=True, record=record):
        if edge.child_id == b.pk:
            return (
                RelationshipType.FOSTER_CHILD
                if edge.kind == ParentageKind.FOSTER
                else RelationshipType.CHILD
            )
    return None


def _spousal_label(
    a: Kinsperson, b: Kinsperson, viewer: object, record: KinRecord | None
) -> str | None:
    """SPOUSE / STEP_PARENT / STEP_CHILD via active unions and step-parent derivation."""
    if any(s.pk == b.pk for s in spouses_of(a, viewer, record=record)):
        return RelationshipType.SPOUSE
    if any(s.pk == b.pk for s in step_parents_of(a, viewer, record=record)):
        return RelationshipType.STEP_PARENT
    if any(s.pk == a.pk for s in step_parents_of(b, viewer, record=record)):
        return RelationshipType.STEP_CHILD
    return None


def _foster_parent_ids(person: Kinsperson, viewer: object, record: KinRecord | None) -> set[int]:
    edges = parents_of(person, viewer, include_foster=True, record=record)
    return {e.parent_id for e in edges if e.kind == ParentageKind.FOSTER}


def _shares_foster_parent(
    a: Kinsperson, b: Kinsperson, viewer: object, record: KinRecord | None
) -> bool:
    """Whether ``a`` and ``b`` share a foster parent (foster-sibling test)."""
    return bool(_foster_parent_ids(a, viewer, record) & _foster_parent_ids(b, viewer, record))


def _grandparent_label(
    b: Kinsperson, viewer: object, lineage_parents: list[Kinsperson], record: KinRecord | None
) -> str | None:
    """GRANDPARENT if ``b`` is a parent of one of ``a``'s parents."""
    for parent in lineage_parents:
        if any(e.parent_id == b.pk for e in parents_of(parent, viewer, record=record)):
            return RelationshipType.GRANDPARENT
    return None


def _grandchild_label(
    a: Kinsperson, b: Kinsperson, viewer: object, record: KinRecord | None
) -> str | None:
    """GRANDCHILD if ``b`` is a child of one of ``a``'s children."""
    for edge in children_of(a, viewer, record=record):
        if any(e.child_id == b.pk for e in children_of(edge.child, viewer, record=record)):
            return RelationshipType.GRANDCHILD
    return None


def _aunt_uncle_label(
    b: Kinsperson, viewer: object, lineage_parents: list[Kinsperson], record: KinRecord | None
) -> str | None:
    """AUNT_UNCLE if ``b`` is a sibling of one of ``a``'s parents."""
    for parent in lineage_parents:
        if b.pk in siblings_of(parent, viewer, record=record):
            return RelationshipType.AUNT_UNCLE
    return None


def _niece_nephew_label(
    b: Kinsperson, viewer: object, my_siblings: dict[int, Kinsperson], record: KinRecord | None
) -> str | None:
    """NIECE_NEPHEW if ``b`` is a child of one of ``a``'s siblings."""
    for sibling in my_siblings.values():
        if any(e.child_id == b.pk for e in children_of(sibling, viewer, record=record)):
            return RelationshipType.NIECE_NEPHEW
    return None


def _cousin_label(
    b: Kinsperson, viewer: object, lineage_parents: list[Kinsperson], record: KinRecord | None
) -> str | None:
    """COUSIN if ``b`` is a child of a sibling of one of ``a``'s parents."""
    for parent in lineage_parents:
        aunts = _people_by_id(set(siblings_of(parent, viewer, record=record)), record)
        for aunt in aunts.values():
            if any(e.child_id == b.pk for e in children_of(aunt, viewer, record=record)):
                return RelationshipType.COUSIN
    return None


def _in_law_label(
    a: Kinsperson,
    b: Kinsperson,
    viewer: object,
    my_siblings: dict[int, Kinsperson],
    record: KinRecord | None,
) -> str | None:
    """IN_LAW: a spouse's blood relative, or a blood relative's spouse."""
    for spouse in spouses_of(a, viewer, record=record):
        if derive_blood_only(spouse, b, viewer, record=record):
            return RelationshipType.IN_LAW
    for sibling in my_siblings.values():
        if any(s.pk == b.pk for s in spouses_of(sibling, viewer, record=record)):
            return RelationshipType.IN_LAW
    return None


def _incarnation_label(
    a: Kinsperson, b: Kinsperson, viewer: object, record: KinRecord | None
) -> str | None:
    """PAST_INCARNATION / LATER_INCARNATION via the shared soul chain, else None."""
    if record is not None and viewer is record.viewer:
        # One read of ``a``'s chain serves every person labelled against ``a``.
        if a.pk not in record.incarnation_chains:
            record.incarnation_chains[a.pk] = incarnation_chain_of(a, viewer)
        chain = record.incarnation_chains[a.pk]
    else:
        chain = incarnation_chain_of(a, viewer)
    for inc in chain:
        if inc.kinsperson_id == b.pk:
            own_seqs = [i.sequence for i in a.incarnations.all() if fact_visible(i, viewer)]
            if own_seqs and inc.sequence < max(own_seqs):
                return RelationshipType.PAST_INCARNATION
            return RelationshipType.LATER_INCARNATION
    return None


def derive_relationship(  # noqa: C901
    a: Kinsperson, b: Kinsperson, viewer: object, *, record: KinRecord | None = None
) -> str | None:
    """Label the visible relationship from ``a`` to ``b`` (or None).

    Precedence: self → parent/child (typed; foster labeled distinctly) →
    sibling/half → spouse → step → grandparent/grandchild → aunt/uncle →
    niece/nephew → cousin → in-law → soul chain. Blood vs marriage vs foster
    is never ambiguous: the label carries it.

    ``record`` (``load_kin_record``) is for labelling many people against one:
    the walk reads it in place of the database for whoever it covers, and
    answers the same with or without it.
    """
    if a.pk == b.pk:
        return RelationshipType.SELF

    direct = _direct_parent_child_label(a, b, viewer, record)
    if direct is not None:
        return direct

    sibling_label = siblings_of(a, viewer, record=record).get(b.pk)
    if sibling_label is not None:
        return sibling_label

    spousal = _spousal_label(a, b, viewer, record)
    if spousal is not None:
        return spousal

    # Foster-sibling: share a foster parent.
    if _shares_foster_parent(a, b, viewer, record):
        return RelationshipType.FOSTER_SIBLING

    lineage_parents = [e.parent for e in parents_of(a, viewer, record=record)]
    grandparent = _grandparent_label(b, viewer, lineage_parents, record)
    if grandparent is not None:
        return grandparent
    grandchild = _grandchild_label(a, b, viewer, record)
    if grandchild is not None:
        return grandchild
    aunt_uncle = _aunt_uncle_label(b, viewer, lineage_parents, record)
    if aunt_uncle is not None:
        return aunt_uncle
    my_siblings = _people_by_id(set(siblings_of(a, viewer, record=record)), record)
    niece_nephew = _niece_nephew_label(b, viewer, my_siblings, record)
    if niece_nephew is not None:
        return niece_nephew
    cousin = _cousin_label(b, viewer, lineage_parents, record)
    if cousin is not None:
        return cousin

    # In-law: spouse's blood relative, or blood relative's spouse.
    in_law = _in_law_label(a, b, viewer, my_siblings, record)
    if in_law is not None:
        return in_law

    return _incarnation_label(a, b, viewer, record)


def derive_blood_only(
    a: Kinsperson, b: Kinsperson, viewer: object, *, record: KinRecord | None = None
) -> bool:
    """Whether ``b`` is a visible blood/lineage relative of ``a`` (no unions)."""
    if any(e.parent_id == b.pk for e in parents_of(a, viewer, record=record)):
        return True
    if any(e.child_id == b.pk for e in children_of(a, viewer, record=record)):
        return True
    return b.pk in siblings_of(a, viewer, record=record)


# ---------------------------------------------------------------------------
# Tree payload
# ---------------------------------------------------------------------------


@dataclass
class FamilyTreePayload:
    """Viewer-appropriate graph payload for a family's tree (or an ego-centric one).

    ``family`` is ``None`` for a familyless subject's payload (Misbegotten,
    tarot-named) — having no house is not the same as having no kin, so the
    node/edge/union lists are populated the same way either way.
    """

    family: Family | None = None
    # The Organization rooted in the family, when one exists, and the realm the
    # family page reads under: the house's realm, else the family's
    # ``origin_realm``, else blank (#4209).
    house: Organization | None = None
    realm_name: str = ""
    nodes: list[dict] = field(default_factory=list)
    parentage: list[dict] = field(default_factory=list)
    unions: list[dict] = field(default_factory=list)


def _tree_names(people: dict[int, Kinsperson], within: Family | None) -> dict[int, TreeNames]:
    """``tree_names_for`` over the whole tree (#4209): one batched call.

    Naming (particles, styles, the née grammar) lives in
    ``world.societies.houses``, which imports this module, so the dependency
    is lazy on this side.
    """
    from world.societies.houses.services import tree_names_for  # noqa: PLC0415

    return tree_names_for(list(people.values()), within=within)


def _roster_entries_by_sheet(people: dict[int, Kinsperson]) -> dict[int, int]:
    """``{sheet pk: RosterEntry pk}`` for every sheet-bound node, in one query.

    The sheet route (``/characters/:id``) takes a RosterEntry pk, not the
    CharacterSheet pk a node carries as ``sheet_id``; the two are different
    id spaces (#4210). Batched here rather than read off ``person.sheet.
    roster_entry`` per node, which would be a query per sheeted kinsperson.
    """
    sheet_ids = [p.sheet_id for p in people.values() if p.sheet_id is not None]
    if not sheet_ids:
        return {}
    return dict(
        RosterEntry.objects.filter(character_sheet_id__in=sheet_ids).values_list(
            "character_sheet_id", "pk"
        )
    )


def _node_dict(
    person: Kinsperson,
    viewer: object,
    entry_by_sheet: dict[int, int],
    names: dict[int, TreeNames],
) -> dict:
    """One Kinsperson as a payload node dict — the single node-shape definition.

    ``entry_by_sheet`` is ``_roster_entries_by_sheet`` over the whole tree;
    ``roster_entry_id`` is null for an unsheeted node and for a sheet with no
    roster entry, so a client links only where a sheet page exists. ``names``
    is ``_tree_names`` over the whole tree (#4209): ``full_name`` is the
    full-formal composed name the roll and the selected entry print, and
    ``short_name`` the tree form the graphic prints.

    ``is_deceased`` is the value the VIEWER is entitled to, not the
    mechanical truth (#3983): a house can put it about that an heir died,
    and until the viewer knows better the public tree has to read the way
    the world reads. So for an ordinary viewer a believed death IS death
    here, and ``believed_deceased`` is not on the node at all — shipping
    the flag beside the truth would hand any client the very fact it hides.
    ``OMNISCIENT`` (staff) gets both raw: the truth in ``is_deceased`` and
    the public belief alongside it.
    """
    omniscient = viewer is OMNISCIENT
    node = {
        "id": person.pk,
        "name": person.display_name,
        "tier": person.definition_tier,
        "family_id": person.family_id,
        "is_deceased": viewer_sees_deceased(person, viewer),
        # The record's own facts (#4239): a missing person is missing to
        # everyone, and the obituary is what the record says by definition.
        "is_missing": person.is_missing,
        "obituary": person.obituary,
        "is_appable": person.is_appable and person.sheet_id is None,
        # CharacterSheet pk when this node is sheet-bound, else null (#3003
        # Task 8) — a distinct id space from ``person.pk`` above; the web
        # kinship panel needs it to query GET .../kin/relationship/ without
        # conflating Kinsperson pks with CharacterSheet pks.
        "sheet_id": person.sheet_id,
        "roster_entry_id": (
            entry_by_sheet.get(person.sheet_id) if person.sheet_id is not None else None
        ),
        "full_name": names[person.pk].full,
        "short_name": names[person.pk].short,
        # ``Gender`` has ``key`` and ``display_name``, no ``name``; the old
        # ``.name`` read raised for any node with a gender set (#4209 fix-on-sight).
        "gender": person.gender.display_name if person.gender_id else "",
        "age": person.age,
        "description": person.description,
    }
    if omniscient:
        node["believed_deceased"] = person.believed_deceased
    return node


def _face_node_id(face: UnionFace) -> int:
    """A node id for a face: negative, so it is no Kinsperson pk and points at nobody."""
    return -face.pk


def _face_node_dict(face: UnionFace) -> dict:
    """A spouse known only as the face that married (#5403): the name and nothing else.

    Same keys as ``_node_dict``. Everything that belongs to the character is blank.
    """
    return {
        "id": _face_node_id(face),
        "name": face.face_name,
        "tier": DefinitionTier.NAME_ONLY,
        "family_id": None,
        "is_deceased": False,
        "is_missing": False,
        "obituary": "",
        "is_appable": False,
        "sheet_id": None,
        "roster_entry_id": None,
        "full_name": face.face_name,
        "short_name": face.face_name,
        "gender": "",
        "age": None,
        "description": "",
    }


def _edge_dict(edge: ParentageEdge) -> dict:
    """One parentage edge as a payload dict — the single edge-shape definition.

    ``edge`` reaches here only after passing ``fact_visible`` for the viewer
    (public record, a knowing viewer, or ``OMNISCIENT`` — see
    ``_populate_edges_and_unions``), so a non-public edge at this point is,
    by construction, one the viewer sees only via secret knowledge or staff
    bypass — hence ``via_secret`` needs no further per-viewer check beyond
    ``is_public_record``.
    """
    return {
        "child_id": edge.child_id,
        "parent_id": edge.parent_id,
        "kind": edge.kind,
        "is_true": edge.is_true,
        "via_secret": not edge.is_public_record,
    }


def _union_dict(union: Union, member_pks: list[int]) -> dict:
    """One union as a payload dict — the single union-shape definition."""
    return {
        "id": union.pk,
        "kind": union.kind.name,
        "member_ids": member_pks,
        "ended": union.ended_at is not None,
        "confers_wedlock": union.kind.confers_wedlock,
    }


def _populate_edges_and_unions(
    payload: FamilyTreePayload, people: dict[int, Kinsperson], viewer: object
) -> None:
    """Fill ``payload.parentage``/``.unions`` from visible facts among ``people``.

    Shared by ``family_tree_for`` and ``kin_tree_for_sheet`` — how ``people``
    gets assembled differs (family membership vs. an ego-centric walk), but
    turning that node set into visible edges/unions is identical.
    """
    edges = _visible_edges(Q(child_id__in=people) | Q(parent_id__in=people), viewer)
    for edge in edges:
        if edge.child_id not in people or edge.parent_id not in people:
            continue
        payload.parentage.append(_edge_dict(edge))

    for union, members, faces in _visible_unions_among(people, viewer):
        member_pks = [m.pk for m in members if m.pk in people]
        member_pks.extend(_face_node_id(face) for face in faces)
        min_rendered = 2
        if len(member_pks) < min_rendered:
            continue
        payload.nodes.extend(_face_node_dict(face) for face in faces)
        payload.unions.append(_union_dict(union, member_pks))


def _visible_unions_among(
    ids: Iterable[int], viewer: object
) -> list[tuple[Union, list[Kinsperson], list[UnionFace]]]:
    """Visible unions with at least one member in ``ids``, each with its members.

    The members are those shown as themselves; the faces are the spouses ``viewer`` reads
    only as a face (#5403). Such a union is listed only where a member shown as themself
    is in ``ids``, so it never hangs from the character behind the face.

    The per-person ``unions_of`` is right for a relationship walk; a tree
    builder asking it once per node paid two queries per node (#4209). Three
    queries for the whole set: the unions, their through rows, the people.

    Never ``prefetch_related("members")`` here. A person in two unions (a
    marriage and a dalliance, a remarriage) is one identity-mapped instance;
    Django tags it with the last union it saw, so the earlier union lost that
    member and, at two members, fell out of the tree (#5017; the shape
    `shared-instance-prefetch-reviewer` reads for, after #4607).
    """
    unions = [
        u
        for u in Union.objects.filter(members__in=ids).distinct().select_related("kind", "secret")
        if fact_visible(u, viewer)
    ]
    rows = Union.members.through.objects.filter(union_id__in=[u.pk for u in unions]).values_list(
        "union_id", "kinsperson_id"
    )
    kin_ids_by_union: dict[int, list[int]] = defaultdict(list)
    for union_id, kin_id in rows:
        kin_ids_by_union[union_id].append(kin_id)
    people = _people_by_id({k for ks in kin_ids_by_union.values() for k in ks})
    wanted = set(ids)
    listed = []
    for union in unions:
        standing = faces_standing_in(union, viewer)
        members = [people[k] for k in kin_ids_by_union.get(union.pk, [])]
        shown = [m for m in members if m.sheet_id not in standing]
        if standing and not any(m.pk in wanted for m in shown):
            continue
        faces = [standing[m.sheet_id] for m in members if m.sheet_id in standing]
        listed.append((union, shown, faces))
    return listed


def _fill_payload(
    payload: FamilyTreePayload,
    people: dict[int, Kinsperson],
    viewer: object,
    *,
    within: Family | None,
) -> None:
    """Nodes, edges and unions for an assembled ``people`` set.

    Shared by both builders: the per-tree batches (roster entries, names)
    run once here, then every node is shaped by ``_node_dict``.
    """
    entry_by_sheet = _roster_entries_by_sheet(people)
    names = _tree_names(people, within)
    payload.nodes = [_node_dict(p, viewer, entry_by_sheet, names) for p in people.values()]
    _populate_edges_and_unions(payload, people, viewer)


def family_tree_for(family: Family, viewer: object) -> FamilyTreePayload:
    """Assemble the visible tree for ``family``: its people and their nearest kin.

    Nodes: everyone with an active membership, plus visible union partners
    of members (so in-laws render), plus every visible parent and child of a
    member (#4209): a member's child born into another house, a spouse's
    child from an earlier union, or a secret bastard for the viewer who
    knows, sit on the roll without being of the name. Each hop is
    viewer-filtered, so a secret relative appears only for a knower or
    staff. Edges: visible parentage among included nodes; visible unions
    with 2+ included members. Hidden facts the viewer knows are included
    flagged ``via_secret``; false public facts are included flagged
    ``is_true=False`` only for viewers who know the truth.
    """
    from world.societies.houses.services import (  # noqa: PLC0415
        house_for_family,
        realm_for_house,
    )

    member_ids = set(
        FamilyMembership.objects.filter(family=family, ended_at__isnull=True).values_list(
            "kinsperson_id", flat=True
        )
    )
    people = {p.pk: p for p in Kinsperson.objects.filter(pk__in=member_ids)}
    # Union partners of members (``spouses_of`` for the whole set in one
    # query): active unions only, every member of each.
    for union, members, _faces in _visible_unions_among(member_ids, viewer):
        if union.ended_at is None:
            for partner in members:
                people.setdefault(partner.pk, partner)
    # One hop out along every visible parentage edge that touches a member,
    # in one query: the other end joins the roll whether or not it is of the
    # name. ``_visible_edges`` applies the viewer's gate to each edge.
    for edge in _visible_edges(Q(child_id__in=member_ids) | Q(parent_id__in=member_ids), viewer):
        people.setdefault(edge.parent_id, edge.parent)
        people.setdefault(edge.child_id, edge.child)

    house = house_for_family(family)
    realm = realm_for_house(house) or family.origin_realm
    payload = FamilyTreePayload(
        family=family,
        house=house,
        realm_name=realm.name if realm is not None else "",
    )
    _fill_payload(payload, people, viewer, within=family)
    return payload


def kin_tree_for_sheet(sheet: CharacterSheet, viewer: object) -> FamilyTreePayload:
    """The kin graph centred on ``sheet``, viewer-filtered.

    Family-bound characters get their family's tree unchanged (delegates to
    ``family_tree_for``). Familyless characters (Misbegotten, tarot-named)
    get an ego-centric payload built from the same walks and the same
    node/edge/union dict shapes, so having no house is not the same as
    having no kin. No ``Kinsperson`` node at all (no CG kinship record yet)
    returns an empty payload.
    """
    node = Kinsperson.objects.filter(sheet=sheet).first()
    if node is None:
        return FamilyTreePayload(family=None)
    if node.family is not None:
        return family_tree_for(node.family, viewer)

    people = {node.pk: node}
    for edge in parents_of(node, viewer, include_foster=True):
        people.setdefault(edge.parent_id, edge.parent)
    for edge in children_of(node, viewer, include_foster=True):
        people.setdefault(edge.child_id, edge.child)
    for sibling in _people_by_id(set(siblings_of(node, viewer))).values():
        people.setdefault(sibling.pk, sibling)
    for partner in spouses_of(node, viewer):
        people.setdefault(partner.pk, partner)
    for step in step_parents_of(node, viewer):
        people.setdefault(step.pk, step)

    payload = FamilyTreePayload(family=None)
    _fill_payload(payload, people, viewer, within=None)
    return payload


def open_slots_for(
    family: Family, *, held: HeldPicks | None = None
) -> tuple[list[Kinsperson], list[KinSlotPool]]:
    """CG surface: unclaimed appable nodes + non-empty pools for a family.

    Nothing for a family CG cannot offer (``is_playable=False``): the family
    page reads the same seats (#4209), and a seat nobody may claim is not open.
    ``held`` is what other live applications hold against the viewer (#6162): a
    held slot is left out, and so is a pool with no place left once theirs are
    counted. ``None`` (no viewer) leaves out nothing more.
    """
    if not family.is_playable:
        return [], []
    nodes = list(
        Kinsperson.objects.filter(family=family, is_appable=True, sheet__isnull=True)
        .exclude(pk__in=held.slot_ids if held is not None else ())
        .prefetch_related("allowed_genders")  # noqa: PREFETCH_STRING — see above
    )
    pools = list(
        KinSlotPool.objects.filter(family=family, count_remaining__gt=0).prefetch_related(
            "parents",  # noqa: PREFETCH_STRING — no to_attr on SharedMemoryModel (leak)
            "allowed_genders",  # noqa: PREFETCH_STRING
        )
    )
    if held is not None:
        pools = [pool for pool in pools if held.pool_room(pool) > 0]
    return nodes, pools


def available_characters_by_family(
    family_ids: Iterable[int], *, held: HeldPicks | None = None
) -> dict[int, int]:
    """How many new characters each of these families can still seat (#6163).

    The count is the unclaimed appable nodes plus the places left in the
    family's pools, with what other live applications hold (``held``, #6162)
    taken off: the same two tests ``open_slots_for`` applies to one family.
    Two flat queries for a whole family list. A family with nothing open is
    absent from the mapping, which a caller reads as 0.
    """
    ids = list(family_ids)
    if not ids:
        return {}
    counts: dict[int, int] = defaultdict(int)
    for family_id in (
        Kinsperson.objects.filter(family_id__in=ids, is_appable=True, sheet__isnull=True)
        .exclude(pk__in=held.slot_ids if held is not None else ())
        .values_list("family_id", flat=True)
    ):
        counts[family_id] += 1
    for pool in KinSlotPool.objects.filter(family_id__in=ids, count_remaining__gt=0):
        room = pool.count_remaining if held is None else held.pool_room(pool)
        if room > 0:
            counts[pool.family_id] += room
    return dict(counts)


def open_seat_family_ids(family_ids: Iterable[int], *, held: HeldPicks | None = None) -> set[int]:
    """Which of these families a new character can still be seated in (#5130).

    A family is joined through a seat staff opened: an unclaimed appable node,
    or a pool with openings left. Read off ``available_characters_by_family``
    (the families whose count is above zero), so the yes or no and the count a
    family list shows never disagree; ``held`` (#6162) included.
    """
    return set(available_characters_by_family(family_ids, held=held))


def relations_to(head: Kinsperson | None, people: Iterable[Kinsperson]) -> dict[int, str | None]:
    """What each person is to ``head`` on the public record, by person pk (#5130).

    ``RelationshipType.SELF`` for ``head``'s own node, ``CHILD`` for a child of
    ``head``, and so on. Where the walk has no word and the two are kin all the
    same, ``KIN_AT_A_REMOVE`` (owner ruling 2026-11-15: no "second cousin once
    removed" on a card). None where no relationship is on record or there is no
    head. Read as an anonymous viewer, so a hidden parentage never shows: this
    feeds the seat cards in character creation, which anyone may read.
    """
    people = list(people)
    if head is None:
        return {person.pk: None for person in people}
    # One read of the kin around the head and the seats, then every label from it:
    # the walk alone asks the same questions of the head's relatives per seat.
    record = load_kin_record([head, *people], None)
    relations = {
        person.pk: derive_relationship(head, person, None, record=record) for person in people
    }
    unnamed = [person for person in people if relations[person.pk] is None]
    for pk in _kin_at_a_remove(head, unnamed):
        relations[pk] = KIN_AT_A_REMOVE
    return relations


# How far up the public record the kin walk climbs: one query a generation for
# every seat together, so the bound is a cost ceiling, not a rule of kinship.
_KIN_WALK_GENERATIONS = 8

_BORN_TO_THE_NAME = (MembershipBasis.BORN, MembershipBasis.FOUNDING)


def _kin_at_a_remove(head: Kinsperson, people: list[Kinsperson]) -> set[int]:
    """Which of ``people`` are kin of ``head`` though the walk named no relation.

    Two stored facts make kin: a shared ancestor on the public record (one of
    the two may be that ancestor), or both born to the same family's name, which
    is how a cousin written into a house with no parents on record is kin of its
    head.
    """
    if not people:
        return set()
    lines = _public_ancestor_lines([head, *people])
    kin = {person.pk for person in people if lines[head.pk] & lines[person.pk]}
    born = FamilyMembership.objects.filter(
        kinsperson__in=[head, *people], ended_at__isnull=True, basis__in=_BORN_TO_THE_NAME
    ).values_list("kinsperson_id", "family_id")
    families: dict[int, set[int]] = defaultdict(set)
    for kinsperson_id, family_id in born:
        families[kinsperson_id].add(family_id)
    kin |= {person.pk for person in people if families[head.pk] & families[person.pk]}
    return kin


def _public_ancestor_lines(people: list[Kinsperson]) -> dict[int, set[int]]:
    """Each person's ancestors on the public record, themselves included.

    Foster parents are not lineage, as in ``parents_of``. Climbs every line at
    once, one query a generation, up to ``_KIN_WALK_GENERATIONS``.
    """
    lines = {person.pk: {person.pk} for person in people}
    frontiers = {person.pk: {person.pk} for person in people}
    for _ in range(_KIN_WALK_GENERATIONS):
        wanted = set().union(*frontiers.values())
        if not wanted:
            break
        parents: dict[int, set[int]] = defaultdict(set)
        for edge in _visible_edges(Q(child_id__in=wanted), None):
            if edge.kind != ParentageKind.FOSTER:
                parents[edge.child_id].add(edge.parent_id)
        for pk, frontier in frontiers.items():
            climbed = set().union(*(parents[child] for child in frontier)) - lines[pk]
            lines[pk] |= climbed
            frontiers[pk] = climbed
    return lines

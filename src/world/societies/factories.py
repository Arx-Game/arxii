"""
Factory definitions for societies system tests.

Provides efficient test data creation using factory_boy to improve
test performance and maintainability.
"""

import factory
import factory.django as factory_django

from world.character_creation.factories import RealmFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.journals.factories import JournalEntryFactory
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.societies.constants import (
    NamedOrganizationRole,
    ObligationOrigin,
    ObligationState,
    OrganizationRelationKind,
    OrganizationReputationCause,
)
from world.societies.membership_services import base_rank_for_organization
from world.societies.models import (
    CovenantLegendCredit,
    DistinctionOrganizationGrant,
    DistinctionOrganizationTie,
    DistinctionPrestigeGrant,
    LegendDeedStory,
    LegendEntry,
    LegendEvent,
    LegendHonor,
    LegendLevelCalibration,
    LegendSourceType,
    LegendSpread,
    NamedOrganization,
    Organization,
    OrganizationMembership,
    OrganizationMembershipOffer,
    OrganizationObligation,
    OrganizationRank,
    OrganizationRelation,
    OrganizationReputation,
    OrganizationReputationEvent,
    OrganizationReputationReasonLine,
    OrganizationType,
    OrgAppeal,
    OrgAppealSignon,
    PhilosophicalArchetype,
    Society,
    SocietyReputation,
    Vacancy,
)


class PhilosophicalArchetypeFactory(factory_django.DjangoModelFactory):
    """Factory for PhilosophicalArchetype — a named six-axis moral framing."""

    class Meta:
        model = PhilosophicalArchetype
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Archetype {n}")
    description = factory.Faker("sentence")
    # Axis deltas default to 0; tests set the ones they exercise.
    mercy_delta = 0
    method_delta = 0
    status_delta = 0
    change_delta = 0
    allegiance_delta = 0
    power_delta = 0


class SocietyFactory(factory_django.DjangoModelFactory):
    """Factory for creating Society instances."""

    class Meta:
        model = Society
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Society {n}")
    description = factory.Faker("paragraph")
    realm = factory.SubFactory(RealmFactory)

    # Principle values - all default to 0
    mercy = 0
    method = 0
    status = 0
    change = 0
    allegiance = 0
    power = 0


class OrganizationTypeFactory(factory_django.DjangoModelFactory):
    """Factory for creating OrganizationType instances."""

    class Meta:
        model = OrganizationType
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"org_type_{n}")

    # Default rank titles
    rank_1_title = "Leader"
    rank_2_title = "Officer"
    rank_3_title = "Member"
    rank_4_title = "Associate"
    rank_5_title = "Contact"


class OrganizationFactory(factory_django.DjangoModelFactory):
    """Factory for creating Organization instances."""

    class Meta:
        model = Organization
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Organization {n}")
    description = factory.Faker("paragraph")
    society = factory.SubFactory(SocietyFactory)
    org_type = factory.SubFactory(OrganizationTypeFactory)

    # Principle overrides - all null by default (inherit from society)
    mercy_override = None
    method_override = None
    status_override = None
    change_override = None
    allegiance_override = None
    power_override = None

    # Rank title overrides - all blank by default (inherit from org_type)
    rank_1_title_override = ""
    rank_2_title_override = ""
    rank_3_title_override = ""
    rank_4_title_override = ""
    rank_5_title_override = ""


class OrganizationMembershipFactory(factory_django.DjangoModelFactory):
    """
    Factory for creating OrganizationMembership instances.

    Note: The persona must be PRIMARY or ESTABLISHED type
    to pass model validation. PersonaFactory defaults to ESTABLISHED.

    ``rank`` may be passed as an ``OrganizationRank`` instance or as an
    integer tier (1-5) that will be looked up on ``organization.ranks``.
    """

    class Meta:
        model = OrganizationMembership

    organization = factory.SubFactory(OrganizationFactory)
    persona = factory.SubFactory(PersonaFactory)
    rank = factory.LazyAttribute(lambda obj: base_rank_for_organization(obj.organization))

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        rank = kwargs.get("rank")
        if isinstance(rank, int):
            kwargs["rank"] = kwargs["organization"].ranks.get(tier=rank)
        return super()._create(model_class, *args, **kwargs)


class OrganizationRankFactory(factory_django.DjangoModelFactory):
    """Factory for creating OrganizationRank instances.

    Prefer ``OrganizationFactory`` for normal tests: it auto-creates the
    default five-tier ladder. Use this factory when you need an extra rank
    or a custom rank for a specific organization.
    """

    class Meta:
        model = OrganizationRank

    organization = factory.SubFactory(OrganizationFactory)
    name = factory.Sequence(lambda n: f"Rank {n}")
    tier = factory.Sequence(lambda n: n + 1)


class VacancyFactory(factory_django.DjangoModelFactory):
    """An opening on a family org (#3648). Pass organization= with a family set."""

    class Meta:
        model = Vacancy

    organization = factory.SubFactory(OrganizationFactory)
    name = factory.Sequence(lambda n: f"Vacancy {n}")
    description = "Someone the family needs."


class OrganizationMembershipOfferFactory(factory_django.DjangoModelFactory):
    """Factory for creating OrganizationMembershipOffer instances."""

    class Meta:
        model = OrganizationMembershipOffer

    organization = factory.SubFactory(OrganizationFactory)
    from_persona = factory.SubFactory(PersonaFactory)
    to_persona = factory.SubFactory(PersonaFactory)
    kind = OrganizationMembershipOffer.Kind.INVITE
    status = OrganizationMembershipOffer.Status.PENDING


class OrgAppealFactory(factory_django.DjangoModelFactory):
    """Factory for OrgAppeal instances (#3293)."""

    class Meta:
        model = OrgAppeal

    organization = factory.SubFactory(OrganizationFactory)
    petitioner_persona = factory.SubFactory(PersonaFactory)
    title = factory.Sequence(lambda n: f"Appeal {n}")
    body = factory.Faker("paragraph")


class OrgAppealSignonFactory(factory_django.DjangoModelFactory):
    """Factory for OrgAppealSignon instances (#3293)."""

    class Meta:
        model = OrgAppealSignon

    appeal = factory.SubFactory(OrgAppealFactory)
    member_persona = factory.SubFactory(PersonaFactory)
    note = ""


class OrganizationObligationFactory(factory_django.DjangoModelFactory):
    """Factory for OrganizationObligation (Golden Hare entrance debt, #2428).

    Defaults to an OWED Academy-entrance row — the Unbound starting-debt
    shape. Pass ``state``/``settled_at``/``settled_by_token`` for a settled row.
    """

    class Meta:
        model = OrganizationObligation

    debtor = factory.SubFactory(CharacterSheetFactory)
    creditor = factory.SubFactory(OrganizationFactory)
    origin = ObligationOrigin.ACADEMY_ENTRANCE
    state = ObligationState.OWED


class SocietyReputationFactory(factory_django.DjangoModelFactory):
    """
    Factory for creating SocietyReputation instances.

    Note: The persona must be PRIMARY or ESTABLISHED type
    to pass model validation. PersonaFactory defaults to ESTABLISHED.
    """

    class Meta:
        model = SocietyReputation

    persona = factory.SubFactory(PersonaFactory)
    society = factory.SubFactory(SocietyFactory)
    value = 0  # Default to neutral reputation


class OrganizationReputationFactory(factory_django.DjangoModelFactory):
    """
    Factory for creating OrganizationReputation instances.

    Note: The persona must be PRIMARY or ESTABLISHED type
    to pass model validation. PersonaFactory defaults to ESTABLISHED.
    """

    class Meta:
        model = OrganizationReputation

    persona = factory.SubFactory(PersonaFactory)
    organization = factory.SubFactory(OrganizationFactory)
    value = 0  # Default to neutral reputation


class OrganizationReputationReasonLineFactory(factory_django.DjangoModelFactory):
    """A staff-authored reason line for one cause (#4448)."""

    class Meta:
        model = OrganizationReputationReasonLine

    cause = OrganizationReputationCause.SECRET_EXPOSED
    text = "{tier}: [authored test line]"

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        # django_get_or_create drops non-lookup kwargs when the row pre-exists.
        text = kwargs.pop("text")
        row, _ = model_class.objects.update_or_create(
            cause=kwargs["cause"], defaults={"text": text}
        )
        return row


class OrganizationReputationEventFactory(factory_django.DjangoModelFactory):
    """One recorded reputation change that cites nothing (a staff adjustment)."""

    class Meta:
        model = OrganizationReputationEvent

    reputation = factory.SubFactory(OrganizationReputationFactory)
    cause = OrganizationReputationCause.STAFF_ADJUSTMENT
    amount = 10
    value_before = 0
    value_after = 10
    tier_before = "unknown"
    tier_after = "unknown"


class LegendSourceTypeFactory(factory_django.DjangoModelFactory):
    """Factory for creating LegendSourceType instances."""

    class Meta:
        model = LegendSourceType
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Source Type {n}")
    description = factory.Faker("sentence")
    display_order = factory.Sequence(lambda n: n)
    is_active = True


class LegendEventFactory(factory_django.DjangoModelFactory):
    """Factory for creating LegendEvent instances."""

    class Meta:
        model = LegendEvent

    title = factory.Sequence(lambda n: f"Legend Event {n}")
    description = factory.Faker("paragraph")
    source_type = factory.SubFactory(LegendSourceTypeFactory)
    base_value = factory.Faker("random_int", min=1, max=100)


class LegendEntryFactory(factory_django.DjangoModelFactory):
    """Factory for creating LegendEntry instances."""

    class Meta:
        model = LegendEntry

    persona = factory.SubFactory(PersonaFactory)
    title = factory.Sequence(lambda n: f"Legendary Deed {n}")
    description = factory.Faker("paragraph")
    base_value = factory.Faker("random_int", min=1, max=100)
    original_base_value = factory.SelfAttribute("base_value")
    source_note = factory.Faker("sentence")
    location_note = factory.Faker("sentence")
    source_type = None
    event = None
    is_active = True
    spread_multiplier = 9


class LegendSpreadFactory(factory_django.DjangoModelFactory):
    """Factory for creating LegendSpread instances."""

    class Meta:
        model = LegendSpread

    legend_entry = factory.SubFactory(LegendEntryFactory)
    spreader_persona = factory.SubFactory(PersonaFactory)
    value_added = factory.Faker("random_int", min=1, max=20)
    description = factory.Faker("paragraph")
    method = factory.Faker("sentence")


class LegendDeedStoryFactory(factory_django.DjangoModelFactory):
    """Factory for creating LegendDeedStory instances."""

    class Meta:
        model = LegendDeedStory

    deed = factory.SubFactory(LegendEntryFactory)
    author = factory.SubFactory(PersonaFactory)
    text = factory.Faker("paragraph")


class CovenantLegendCreditFactory(factory_django.DjangoModelFactory):
    """Factory for creating CovenantLegendCredit instances.

    No django_get_or_create — intentionally omitted so that duplicate
    (entry, covenant) pairs raise IntegrityError in tests that exercise
    the DB constraint.
    """

    class Meta:
        model = CovenantLegendCredit

    entry = factory.SubFactory(LegendEntryFactory)
    covenant = factory.SubFactory("world.covenants.factories.CovenantFactory")


class LegendLevelCalibrationFactory(factory_django.DjangoModelFactory):
    """Factory for LegendLevelCalibration rows."""

    class Meta:
        model = LegendLevelCalibration

    level = factory.Sequence(lambda n: n)
    honor_hares_required = 1
    honor_value_added = 10
    deed_title_threshold = 100


class LegendHonorFactory(factory_django.DjangoModelFactory):
    """Factory for LegendHonor rows.

    No django_get_or_create - intentionally omitted so that duplicate
    (deed, honorer) pairs raise IntegrityError in tests that exercise
    the DB constraint.
    """

    class Meta:
        model = LegendHonor

    deed = factory.SubFactory(LegendEntryFactory)
    honorer = factory.SubFactory(PersonaFactory)
    journal_entry = factory.SubFactory(JournalEntryFactory)
    hares_spent = 1
    value_added = 10


# Specialized factories for common test scenarios


class EstablishedPersonaFactory(PersonaFactory):
    """
    Factory for creating an ESTABLISHED persona.

    Use this when you need a persona that is NOT the primary but can still
    hold organization memberships and reputations.
    """

    name = factory.Sequence(lambda n: f"Alias {n}")
    colored_name = factory.LazyAttribute(lambda obj: f"|m{obj.name}|n")
    persona_type = PersonaType.ESTABLISHED
    is_fake_name = True


class NobleFamilyOrganizationFactory(OrganizationFactory):
    """Factory for creating noble family organizations with appropriate rank titles."""

    org_type = factory.SubFactory(OrganizationTypeFactory, name="noble")


class GuildOrganizationFactory(OrganizationFactory):
    """Factory for creating guild organizations with appropriate rank titles."""

    org_type = factory.SubFactory(OrganizationTypeFactory, name="guild")


class SecretSocietyOrganizationFactory(OrganizationFactory):
    """Factory for creating secret society organizations with appropriate rank titles."""

    org_type = factory.SubFactory(OrganizationTypeFactory, name="secret_society")


class OrganizationRelationFactory(factory_django.DjangoModelFactory):
    """One organization that follows another's reputation changes (#4473)."""

    class Meta:
        model = OrganizationRelation

    organization = factory.SubFactory(OrganizationFactory)
    toward = factory.SubFactory(OrganizationFactory)
    kind = OrganizationRelationKind.ALLY
    share_percent = 25


class NamedOrganizationFactory(factory_django.DjangoModelFactory):
    """An organization a mission award names; pass ``consequence_effect`` for a story one."""

    class Meta:
        model = NamedOrganization

    organization = factory.SubFactory(OrganizationFactory)
    role = NamedOrganizationRole.HARMED
    only_if_exposed = False


class DistinctionPrestigeGrantFactory(factory_django.DjangoModelFactory):
    """A card's starting prestige (#4852); pass ``distinction`` and ``amount``."""

    class Meta:
        model = DistinctionPrestigeGrant

    amount = 150


class DistinctionOrganizationGrantFactory(factory_django.DjangoModelFactory):
    """The membership a card opens (#4852); ``organization`` left ``None`` means the player
    picks at Final Touches."""

    class Meta:
        model = DistinctionOrganizationGrant

    organization = None
    rank = None


class DistinctionOrganizationTieFactory(factory_django.DjangoModelFactory):
    """The tie a card opens (#4856); pass ``distinction`` and, for a kind, ``org_type``."""

    class Meta:
        model = DistinctionOrganizationTie

    org_type = None

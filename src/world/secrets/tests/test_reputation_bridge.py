"""Secret reveal → reputation bridge (#1429).

When a secret becomes known to a society, it feeds the existing renown engine via two channels:
the **diffuse** archetype reading (read through each society's principles, so the same fact nets
opposite signs for opposed societies) and the **relational** victim hit (a direct organization
reputation delta, independent of that org's philosophy). Persona victims are recorded only.
"""

from django.test import TestCase

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.narrative.models import NarrativeMessageDelivery
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import PersonaFactory
from world.secrets.constants import DEFAULT_VICTIM_SEVERITY_BY_LEVEL, SecretLevel
from world.secrets.factories import SecretFactory, SecretVictimFactory
from world.secrets.services import (
    expose_secret,
    grant_secret_knowledge,
    mint_accusation,
    secret_known_to,
)
from world.societies.factories import (
    OrganizationFactory,
    PhilosophicalArchetypeFactory,
    SocietyFactory,
)
from world.societies.models import OrganizationReputation, SocietyReputation


def _piloted_character():
    """A roster entry whose character is actively run by an account (a 'piloted' PC)."""
    entry = RosterEntryFactory()
    player_data = PlayerDataFactory(account=AccountFactory())
    RosterTenureFactory(roster_entry=entry, player_data=player_data)
    return entry


def _victim_notified(sheet) -> bool:
    return NarrativeMessageDelivery.objects.filter(recipient_character_sheet=sheet).exists()


class SecretReputationBridgeTests(TestCase):
    def test_diffuse_reading_nets_opposite_signs_per_society(self) -> None:
        secret = SecretFactory(level=SecretLevel.DANGEROUS)
        persona = secret.subject_sheet.primary_persona
        secret.archetypes.add(PhilosophicalArchetypeFactory(power_delta=2))
        pro = SocietyFactory(name="Pro-power", power=5)
        anti = SocietyFactory(name="Anti-power", power=-5)

        result = expose_secret(secret, societies=[pro, anti])

        assert result.society_reputation_deltas[pro.pk] > 0
        assert result.society_reputation_deltas[anti.pk] < 0
        assert SocietyReputation.objects.get(persona=persona, society=pro).value > 0
        assert SocietyReputation.objects.get(persona=persona, society=anti).value < 0

    def test_org_victim_is_hit_independent_of_its_philosophy(self) -> None:
        secret = SecretFactory(level=SecretLevel.CAREFULLY_KEPT)
        persona = secret.subject_sheet.primary_persona
        victim_org = OrganizationFactory()
        SecretVictimFactory(secret=secret, organization=victim_org, severity=None)

        result = expose_secret(secret, societies=[SocietyFactory()])

        expected = -DEFAULT_VICTIM_SEVERITY_BY_LEVEL[SecretLevel.CAREFULLY_KEPT]
        assert result.organization_victim_deltas[victim_org.pk] == expected
        assert (
            OrganizationReputation.objects.get(persona=persona, organization=victim_org).value
            == expected
        )

    def test_explicit_severity_overrides_the_level_default(self) -> None:
        secret = SecretFactory(level=SecretLevel.DANGEROUS)
        persona = secret.subject_sheet.primary_persona
        org = OrganizationFactory()
        SecretVictimFactory(secret=secret, organization=org, severity=42)

        expose_secret(secret, societies=[SocietyFactory()])

        assert OrganizationReputation.objects.get(persona=persona, organization=org).value == -42

    def test_npc_persona_victim_is_not_prompted(self) -> None:
        # A persona victim with no PC behind it (no roster entry / account) has no one to decide
        # a relationship effect — nothing fires.
        secret = SecretFactory()
        victim_persona = PersonaFactory()  # no roster entry → not piloted
        SecretVictimFactory(secret=secret, organization=None, persona=victim_persona)

        result = expose_secret(secret, societies=[SocietyFactory()])

        assert result.notified_persona_victim_ids == ()
        assert not _victim_notified(victim_persona.character_sheet)

    def test_pc_persona_victim_is_granted_knowledge_and_prompted_on_public_exposure(self) -> None:
        # Going public reaches the victim too: a PC victim learns the secret and is prompted to
        # decide a relationship effect of their own (never auto-applied).
        secret = SecretFactory()
        victim_entry = _piloted_character()
        victim_persona = victim_entry.character_sheet.primary_persona
        SecretVictimFactory(secret=secret, organization=None, persona=victim_persona)

        result = expose_secret(secret, societies=[SocietyFactory()])

        assert victim_persona.pk in result.notified_persona_victim_ids
        assert secret_known_to(secret, victim_entry)
        assert _victim_notified(victim_entry.character_sheet)

    def test_victim_is_prompted_on_personal_discovery_too(self) -> None:
        # The high-drama path: the victim learns it personally (investigation / sharing /
        # confession) — grant_secret_knowledge is the chokepoint, so the prompt fires there too.
        secret = SecretFactory()
        victim_entry = _piloted_character()
        SecretVictimFactory(
            secret=secret, organization=None, persona=victim_entry.character_sheet.primary_persona
        )

        grant_secret_knowledge(roster_entry=victim_entry, secret=secret)

        assert _victim_notified(victim_entry.character_sheet)

    def test_a_non_victim_learner_is_not_prompted(self) -> None:
        secret = SecretFactory()
        learner = _piloted_character()  # piloted, but not a victim of this secret

        grant_secret_knowledge(roster_entry=learner, secret=secret)

        assert not _victim_notified(learner.character_sheet)

    def test_diffuse_fires_one_shot_per_society(self) -> None:
        secret = SecretFactory()
        persona = secret.subject_sheet.primary_persona
        secret.archetypes.add(PhilosophicalArchetypeFactory(power_delta=1))
        society = SocietyFactory(power=5)

        first = expose_secret(secret, societies=[society])
        second = expose_secret(secret, societies=[society])

        assert first.society_reputation_deltas != {}
        assert second.society_reputation_deltas == {}
        # Applied exactly once — not doubled by the re-exposure.
        assert (
            SocietyReputation.objects.get(persona=persona, society=society).value
            == first.society_reputation_deltas[society.pk]
        )

    def test_victims_fire_once_even_as_more_societies_learn(self) -> None:
        secret = SecretFactory(level=SecretLevel.WHISPERS)
        persona = secret.subject_sheet.primary_persona
        org = OrganizationFactory()
        SecretVictimFactory(secret=secret, organization=org)
        s1 = SocietyFactory(name="S1")
        s2 = SocietyFactory(name="S2")

        first = expose_secret(secret, societies=[s1])
        second = expose_secret(secret, societies=[s2])

        assert org.pk in first.organization_victim_deltas
        assert second.organization_victim_deltas == {}
        expected = -DEFAULT_VICTIM_SEVERITY_BY_LEVEL[SecretLevel.WHISPERS]
        rep = OrganizationReputation.objects.get(persona=persona, organization=org)
        assert rep.value == expected


class AccusationExposureTests(TestCase):
    """A minted false ACCUSATION exposes + mints reputation exactly like a true scandal (#1825).

    The feature's central claim: falsity is emergent, so the reveal→reputation bridge is
    provenance-agnostic — a frame-job hits the target's standing until disproven.
    """

    def test_false_accusation_hits_reputation_like_a_true_one(self) -> None:
        accuser = CharacterSheetFactory()
        target = CharacterSheetFactory()
        secret = mint_accusation(
            accuser_persona=accuser.primary_persona,
            subject_persona=target.primary_persona,
            content="They betrayed the Crown.",
            level=SecretLevel.CAREFULLY_KEPT,
        )
        secret.archetypes.add(PhilosophicalArchetypeFactory(power_delta=2))
        victim_org = OrganizationFactory()
        SecretVictimFactory(secret=secret, organization=victim_org, severity=None)
        society = SocietyFactory(name="Pro-power", power=5)

        result = expose_secret(secret, societies=[society])

        # Diffuse channel fires regardless of provenance, and the accusation is now public
        # (in societies_exposed — what the tidings scandal feed reads).
        assert result.society_reputation_deltas[society.pk] != 0
        assert society in secret.societies_exposed.all()
        # The named victim takes the same direct hit a true secret would deal.
        expected = -DEFAULT_VICTIM_SEVERITY_BY_LEVEL[SecretLevel.CAREFULLY_KEPT]
        assert result.organization_victim_deltas[victim_org.pk] == expected
        # The reputation lands on the framed *target*, not the framer.
        assert (
            OrganizationReputation.objects.get(
                persona=target.primary_persona, organization=victim_org
            ).value
            == expected
        )

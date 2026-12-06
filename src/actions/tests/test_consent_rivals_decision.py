"""The RIVALS mode of the consent decision, on the pair a hostile label makes (#3957, #5412).

A stranger blocked, a one-sided hostile label still blocked and a mutual open pair admitted
are typed in ``integration_tests/test_membership_and_consent_journeys.py``
(``KeepingHandsOffHerBody``) through ``consent category body-handling=rivals``,
``relationship declare`` from each side and ``carry_body``. What stays here is the label
declared under a tenure that has since closed, which no reply reads back. The batched sweep
that once answered the same question for a whole scene is gone (#5412); this is the one
decision.
"""

from __future__ import annotations

import django.test

from world.character_sheets.factories import CharacterSheetFactory
from world.consent.constants import ConsentMode
from world.consent.factories import SocialConsentCategoryFactory
from world.consent.services import consent_blocks_targeting
from world.relationships.constants import LabelAwareness, TypeValence
from world.relationships.factories import RelationshipTypeFactory
from world.relationships.services import declare_label, get_or_create_side
from world.roster.factories import grant_test_tenure


class ConsentRivalsDecisionTest(django.test.TestCase):
    """``consent_blocks_targeting`` under a category whose default mode is RIVALS (#3957)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.rival = RelationshipTypeFactory(name="RivalSweep", valence=TypeValence.HOSTILE)

    def _declare(self, *, source, target, tenure, awareness=LabelAwareness.PUBLIC) -> None:
        declare_label(
            side=get_or_create_side(source=source, target=target),
            type=self.rival,
            awareness=awareness,
            tenure=tenure,
        )

    def test_mutual_pair_with_open_tenures_is_admitted(self) -> None:
        owner_sheet = CharacterSheetFactory()
        actor_sheet = CharacterSheetFactory()
        owner_tenure = grant_test_tenure(owner_sheet)
        actor_tenure = grant_test_tenure(actor_sheet)
        category = SocialConsentCategoryFactory(key="sweep-mutual", default_mode=ConsentMode.RIVALS)

        self._declare(source=owner_sheet, target=actor_sheet, tenure=owner_tenure)
        self._declare(source=actor_sheet, target=owner_sheet, tenure=actor_tenure)

        self.assertFalse(
            consent_blocks_targeting(
                owner_tenure=owner_tenure, category=category, actor_tenure=actor_tenure
            )
        )

    def test_one_sided_pair_is_refused(self) -> None:
        owner_sheet = CharacterSheetFactory()
        actor_sheet = CharacterSheetFactory()
        owner_tenure = grant_test_tenure(owner_sheet)
        actor_tenure = grant_test_tenure(actor_sheet)
        category = SocialConsentCategoryFactory(
            key="sweep-one-sided", default_mode=ConsentMode.RIVALS
        )

        # Only owner -> actor; actor never declares the owner hostile back.
        self._declare(source=owner_sheet, target=actor_sheet, tenure=owner_tenure)

        self.assertTrue(
            consent_blocks_targeting(
                owner_tenure=owner_tenure, category=category, actor_tenure=actor_tenure
            )
        )

    def test_label_under_a_closed_tenure_is_refused(self) -> None:
        owner_sheet = CharacterSheetFactory()
        actor_sheet = CharacterSheetFactory()
        owner_tenure = grant_test_tenure(owner_sheet)
        actor_tenure = grant_test_tenure(actor_sheet)
        category = SocialConsentCategoryFactory(key="sweep-closed", default_mode=ConsentMode.RIVALS)

        self._declare(source=owner_sheet, target=actor_sheet, tenure=owner_tenure)
        self._declare(source=actor_sheet, target=owner_sheet, tenure=actor_tenure)
        # The actor's reciprocal label was declared under a tenure that has since closed:
        # known_label_q requires declared_by_tenure__end_date__isnull=True, so this direction
        # no longer counts as "known," and the pair is no longer mutual.
        actor_tenure.end_date = actor_tenure.start_date
        actor_tenure.save(update_fields=["end_date"])

        self.assertTrue(
            consent_blocks_targeting(
                owner_tenure=owner_tenure, category=category, actor_tenure=actor_tenure
            )
        )

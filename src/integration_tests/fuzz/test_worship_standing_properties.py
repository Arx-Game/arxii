"""Fuzz: a character's standing with a being, and what moves it (#5697).

The rules come from ``docs/systems/worship.md`` and the docstrings of
``world.worship.services``, ``favor_services`` and ``prayer_services``:

    Earning: "a positive amount is scaled by the earning rate (100% + the character's favor
        earning modifiers, the Chosen bonus among them ...), rounded down". The rate is "Never
        below 0". "A negative amount is applied as given."
    Owed favor: "Owed favor (#4349) is paid first, from the base amount, before the earning
        rate: only the rest is scaled, added to favor and counted toward an open pledge."
    Patronage: active patronages are "valence set, released_at null", a pact's included, highest
        favor first. Chosen "means a patronage whose valence is set and is not PACT ... not
        released". ``establish_patronage`` is "idempotent; preserves existing favor".
    God's Favorite: "reaching or tying the being's top favor grants the gender-matched
        achievement (God's Favorite Princess / Prince / Chosen; leapfroggers earn it too, prior
        holders keep theirs". Returns None "when the achievement rows aren't seeded".
    Intercession: the trigger is on the character "when favor crosses the divine intercession
        threshold" (80), and there is one of it.
    Worship pool: a spend is refused when "the pool was insufficient (no partial spend)" and both
        ``grant_worship`` and ``spend_worship_pool`` refuse "non-positive amounts".
    Conversion: "Never touches ``DevotionStanding`` ... or the secret side".
    Birth favor: "True only when the character's own tarot card ... matches one of being's
        tarot_cards AND today falls on the character's birthday". "a reversed representation
        still counts". False "with no active GameClock".
    Prayer: at a holy site of the being "the ap spent praying earns base favor of ap //
        prayer_ap_per_favor" (5), "The week's limit is prayer_weekly_ap_cap" (30), and a prayer
        that would pass it is refused "before any AP is spent. Away from a site, or with no AP,
        the prayer is logged and earns nothing."
    Relationships: "save()/clean() sort the pair into pk-ascending order", "swaps the stories
        with their beings", and "a caller can never record the same pair twice".
"""

from __future__ import annotations

from datetime import UTC, datetime

from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils.text import slugify
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from flows.models import Trigger
from integration_tests.fuzz.worship_rows import every_case, forget_rows, make_shrine
from world.achievements.models import Achievement, CharacterAchievement
from world.action_points.factories import ActionPointPoolFactory
from world.action_points.models import ActionPointPool
from world.buildings.factories import BuildingFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet, Gender
from world.game_clock.factories import GameClockFactory
from world.game_clock.week_services import advance_game_week
from world.mechanics.constants import FAVOR_EARNING_CATEGORY_NAME
from world.mechanics.factories import CharacterModifierFactory
from world.mechanics.models import ModifierTarget
from world.roster.factories import grant_test_tenure
from world.secrets.factories import SecretFactory
from world.tarot.factories import TarotCardFactory
from world.worship.constants import BeingRelationshipValence
from world.worship.exceptions import PrayerApLimit, PrayerEmpty
from world.worship.factories import (
    PledgeFactory,
    ShrineDetailsFactory,
    TempleDedicationFactory,
    WorshippedBeingFactory,
    make_chosen,
    wire_miracle_content,
)
from world.worship.favor_services import chosen_patronages_for, ensure_being_modifier_targets
from world.worship.models import (
    BeingRelationship,
    BeingTarotCard,
    DevotionStanding,
    PatronageValence,
    Pledge,
    PledgeCredit,
    Prayer,
    WorshipDeclaration,
    WorshipGrant,
    WorshippedBeing,
)
from world.worship.pledge_services import open_pledge_for, take_pledge
from world.worship.prayer_services import pray
from world.worship.services import (
    active_patronage_for,
    bump_devotion,
    convert_public_worship,
    establish_patronage,
    grant_worship,
    is_birth_favored_by,
    release_patronage,
    spend_worship_pool,
)

INTERCESSION_THRESHOLD = 80
FAVORITE = {
    "female": "God's Favorite Princess",
    "male": "God's Favorite Prince",
    None: "God's Favorite Chosen",
}


def _standing(sheet: CharacterSheet, being: WorshippedBeing) -> DevotionStanding:
    return DevotionStanding.objects.get(character_sheet=sheet, being=being)


class FavorEarnedWithABeing(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.rows = make_shrine(chosen=False)
        ensure_being_modifier_targets(WorshippedBeing.objects.get(pk=cls.rows.being))
        cls.other_pledge = PledgeFactory().pk

    @settings(max_examples=30)
    @given(
        chosen=st.booleans(),
        lever=st.integers(-250, 150),
        favor=st.integers(-10, 60),
        owed=st.integers(0, 30),
        amount=st.integers(-20, 40),
        pledged=st.sampled_from(["this being", "another being", "nobody"]),
    )
    # A Chosen earns at 200%, and 6 owed takes 6 of the 10 before the rate.
    @example(chosen=True, lever=0, favor=10, owed=6, amount=10, pledged="this being")
    @example(chosen=True, lever=50, favor=0, owed=0, amount=3, pledged="this being")
    @example(chosen=False, lever=0, favor=0, owed=9, amount=9, pledged="this being")
    @example(chosen=False, lever=-250, favor=5, owed=0, amount=10, pledged="this being")
    @example(chosen=True, lever=0, favor=6, owed=4, amount=-2, pledged="this being")
    @example(chosen=False, lever=0, favor=0, owed=0, amount=5, pledged="another being")
    @example(chosen=True, lever=0, favor=0, owed=0, amount=3, pledged="nobody")
    def test_earned_favor_pays_the_debt_then_lands_at_the_rate(  # noqa: PLR0913 - one gift's whole situation
        self, chosen: bool, lever: int, favor: int, owed: int, amount: int, pledged: str
    ) -> None:
        forget_rows()
        sheet = CharacterSheet.objects.get(pk=self.rows.sheet)
        being = WorshippedBeing.objects.get(pk=self.rows.being)
        if chosen:
            make_chosen(sheet, being)
        CharacterModifierFactory(
            character=sheet,
            value=lever,
            source__distinction_effect__target=ModifierTarget.objects.get(
                category__name=FAVOR_EARNING_CATEGORY_NAME, target_being=being
            ),
        )
        pledge = {"this being": self.rows.pledge, "another being": self.other_pledge}.get(pledged)
        if pledge is not None:
            take_pledge(sheet, Pledge.objects.get(pk=pledge))
        DevotionStanding.objects.update_or_create(
            character_sheet=sheet,
            being=being,
            defaults={"favor": favor, "owed_favor": owed, "lifetime_favor": 0},
        )

        bump = bump_devotion(sheet, being, amount)

        rate = max(0, 100 + (100 if chosen else 0) + lever)
        paid = min(owed, amount) if amount > 0 else 0
        landed = (amount - paid) * rate // 100 if amount > 0 else amount
        assert (bump.owed_paid, bump.credited) == (paid, landed)
        standing = _standing(sheet, being)
        assert (standing.favor, standing.owed_favor) == (favor + landed, owed - paid)
        assert standing.lifetime_favor == max(landed, 0)
        if pledge is not None:
            progress = landed if pledged == "this being" and amount > 0 else 0
            details = open_pledge_for(sheet)
            assert details.project.current_progress == progress
            assert sum(credit.credited for credit in details.credits.all()) == progress
        if pledged != "this being":
            assert bump.pledge_credit is None
            assert not PledgeCredit.objects.exists()

    @override_settings(SEED_SAMPLE_CONTENT=True)
    @settings(max_examples=25)
    @given(amounts=st.lists(st.integers(-90, 90), min_size=1, max_size=5))
    @example(amounts=[79, 1, 1, -2, 90])
    def test_the_being_watches_over_her_only_at_the_intercession_threshold(
        self, amounts: list[int]
    ) -> None:
        forget_rows()
        wire_miracle_content()
        sheet = CharacterSheet.objects.get(pk=self.rows.sheet)
        being = WorshippedBeing.objects.get(pk=self.rows.being)
        favor = 0
        for amount in amounts:
            bump_devotion(sheet, being, amount)
            favor += amount
            watching = Trigger.objects.filter(
                obj=sheet.character,
                trigger_definition__name="divine_intervention_on_incapacitated",
            ).count()
            assert watching == (1 if favor >= INTERCESSION_THRESHOLD else 0), favor


class WhoCountsAsAPatron(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        bonds=st.lists(
            st.tuples(
                st.sampled_from([None, *PatronageValence.values]),
                st.booleans(),
                st.integers(1, 99),
            ),
            max_size=5,
            unique_by=lambda bond: bond[2],
        )
    )
    @example(
        bonds=[
            (PatronageValence.DEVOTIONAL, False, 5),
            (PatronageValence.DEVOTIONAL, False, 20),
            (PatronageValence.PACT, False, 30),
            (PatronageValence.DEVOTIONAL, True, 40),
            (None, False, 50),
        ]
    )
    @example(bonds=[])
    def test_active_patrons_and_the_chosens_patrons_are_read_by_favor(
        self, bonds: list[tuple[str | None, bool, int]]
    ) -> None:
        forget_rows()
        sheet = CharacterSheetFactory()
        active, chosen = [], []
        for valence, released, favor in bonds:
            being = WorshippedBeingFactory()
            bump_devotion(sheet, being, favor)
            if valence is None:
                continue
            first = establish_patronage(sheet, being, valence=valence).established_at
            again = establish_patronage(sheet, being, valence=valence)
            assert first is not None
            assert again.established_at == first
            assert (again.favor, again.valence) == (favor, valence)
            if released:
                release_patronage(again)
                continue
            active.append((favor, being.pk))
            if valence != PatronageValence.PACT:
                chosen.append((favor, being.pk))
        for read, expected in (
            (active_patronage_for(sheet), active),
            (chosen_patronages_for(sheet), chosen),
        ):
            assert [(row.favor, row.being_id) for row in read] == sorted(expected, reverse=True)


class TheGodsFavorite(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.being = WorshippedBeingFactory().pk
        for key in ("female", "male"):
            Gender.objects.get_or_create(key=key, defaults={"display_name": key.title()})
        cls.people = []
        for key, played in (("female", True), ("male", True), (None, True), ("female", False)):
            gender = Gender.objects.get(key=key) if key else None
            sheet = CharacterSheetFactory(gender=gender)
            if played:
                grant_test_tenure(sheet)
            cls.people.append((sheet.pk, key, played))

    @settings(max_examples=30)
    @given(
        authored=st.booleans(),
        gifts=st.lists(st.tuples(st.integers(0, 3), st.integers(1, 40)), min_size=1, max_size=7),
    )
    # A tie earns it too, and pulling ahead again takes nothing from the other.
    @example(authored=True, gifts=[(1, 10), (0, 10), (1, 5), (2, 3)])
    @example(authored=True, gifts=[(3, 10), (2, 5)])
    @example(authored=True, gifts=[(0, 10)])
    @example(authored=True, gifts=[(2, 5)])
    @example(authored=True, gifts=[(1, 50), (0, 10)])
    @example(authored=False, gifts=[(0, 10)])
    def test_whoever_reaches_the_top_earns_it_and_keeps_it(
        self, authored: bool, gifts: list[tuple[int, int]]
    ) -> None:
        forget_rows()
        if authored:
            for name in FAVORITE.values():
                Achievement.objects.get_or_create(
                    name=name,
                    defaults={"slug": slugify(name), "description": "[text]", "is_active": True},
                )
        being = WorshippedBeing.objects.get(pk=self.being)
        favor = [0] * len(self.people)
        earned: set[tuple[int, str]] = set()
        for who, amount in gifts:
            pk, gender, played = self.people[who]
            bump = bump_devotion(CharacterSheet.objects.get(pk=pk), being, amount)
            favor[who] += amount
            assert bump.standing.favor == favor[who]
            if authored and played and favor[who] == max(favor):
                earned.add((pk, FAVORITE[gender]))
            held = CharacterAchievement.objects.values_list(
                "character_sheet_id", "achievement__name"
            )
            assert set(held) == earned


class TheWorshipPool(HypothesisTestCase):
    @settings(max_examples=30)
    @given(steps=st.lists(st.tuples(st.booleans(), st.integers(-5, 60)), max_size=8))
    @example(steps=[(True, 25), (False, 25), (False, 1), (True, 0), (False, 0)])
    @example(steps=[(True, 10), (False, 11)])
    def test_it_holds_what_was_given_less_what_was_spent(
        self, steps: list[tuple[bool, int]]
    ) -> None:
        forget_rows()
        being = WorshippedBeingFactory()
        giver = CharacterSheetFactory()
        pool = lifetime = 0
        given_rows = []
        for gives, amount in steps:
            if amount <= 0:
                with self.assertRaises(ValueError):
                    if gives:
                        grant_worship(being, amount, granted_by=giver, reason="[reason]")
                    else:
                        spend_worship_pool(being, amount)
            elif gives:
                grant_worship(being, amount, granted_by=giver, reason="[reason]")
                pool += amount
                lifetime += amount
                given_rows.append((amount, giver.pk))
            else:
                assert spend_worship_pool(being, amount) == (amount <= pool)
                pool -= amount if amount <= pool else 0
            stored = WorshippedBeing.objects.filter(pk=being.pk)
            assert stored.values_list("resonance_pool", "lifetime_worship").get() == (
                pool,
                lifetime,
            )
        ledger = WorshipGrant.objects.filter(being=being).order_by("pk")
        assert list(ledger.values_list("amount", "granted_by")) == given_rows


class AConversion(HypothesisTestCase):
    @every_case(declared=[True, False], secret=[True, False], sincere=[True, False, None])
    def test_it_moves_the_public_faith_and_nothing_else(
        self, declared: bool, secret: bool, sincere: bool | None
    ) -> None:
        forget_rows()
        sheet = CharacterSheetFactory()
        old, new, hidden = (WorshippedBeingFactory() for _ in range(3))
        kept_secret = (None, None)
        if declared:
            declaration = WorshipDeclaration.objects.create(character_sheet=sheet, public_being=old)
            if secret:
                declaration.secret_being = hidden
                declaration.secret = SecretFactory(subject_sheet=sheet)
                declaration.save()
                kept_secret = (hidden.pk, declaration.secret_id)
        DevotionStanding.objects.create(
            character_sheet=sheet, being=old, favor=30, lifetime_favor=40
        )

        choice = {} if sincere is None else {"is_sincere": sincere}
        convert_public_worship(sheet, new, **choice)

        assert WorshipDeclaration.objects.filter(character_sheet=sheet).values_list(
            "public_being", "public_is_sincere", "secret_being", "secret"
        ).get() == (new.pk, sincere is not False, *kept_secret)
        assert DevotionStanding.objects.filter(character_sheet=sheet).values_list(
            "being", "favor", "lifetime_favor"
        ).get() == (old.pk, 30, 40)


class BirthFavor(HypothesisTestCase):
    @every_case(
        card=["represents her", "represents her reversed", "another", None],
        birthday=[(9, 14), (9, 15), (8, 14)],
        clock=[True, False],
    )
    def test_it_needs_the_beings_card_and_the_birthday_on_the_games_calendar(
        self, card: str | None, birthday: tuple[int, int], clock: bool
    ) -> None:
        forget_rows()
        being = WorshippedBeingFactory()
        sheet = CharacterSheetFactory(birthday_month=birthday[0], birthday_day=birthday[1])
        if card is not None:
            held = TarotCardFactory()
            sheet.tarot_card = held
            sheet.save()
            stands_for = held if card != "another" else TarotCardFactory()
            BeingTarotCard.objects.create(
                being=being, card=stands_for, is_reversed=card.endswith("reversed")
            )
        if clock:
            GameClockFactory(anchor_ic_time=datetime(3, 9, 14, 12, tzinfo=UTC), paused=True)

        favored = card is not None and card.startswith("represents") and birthday == (9, 14)
        assert is_birth_favored_by(sheet, being) == (favored and clock)
        # A caller that names the day needs no clock.
        assert is_birth_favored_by(sheet, being, today=datetime(9, 9, 14).date()) == favored  # noqa: DTZ001 - a calendar day


class PrayersAtAHolySite(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        building = BuildingFactory()
        cls.room = ObjectDBFactory(db_key="Nave", db_typeclass_path="typeclasses.rooms.Room").pk
        cls.profile = RoomProfileFactory(objectdb_id=cls.room, area=building.area).pk
        cls.building = building.pk
        cls.being = WorshippedBeingFactory().pk
        cls.other = WorshippedBeingFactory().pk
        sheet = CharacterSheetFactory()
        sheet.character.db_location_id = cls.room
        sheet.character.save(update_fields=["db_location"])
        ActionPointPoolFactory(character=sheet, current=200, maximum=200)
        cls.sheet = sheet.pk

    @settings(max_examples=30)
    @given(
        site=st.sampled_from(["shrine", "temple", "another being's shrine", "none"]),
        chosen=st.booleans(),
        prayers=st.lists(st.integers(0, 35), min_size=1, max_size=4),
    )
    @example(site="shrine", chosen=False, prayers=[15, 15, 1, 0])
    @example(site="temple", chosen=True, prayers=[15, 16])
    @example(site="none", chosen=True, prayers=[10])
    @example(site="another being's shrine", chosen=False, prayers=[10])
    def test_time_given_there_earns_favor_up_to_the_weeks_limit(
        self, site: str, chosen: bool, prayers: list[int]
    ) -> None:
        forget_rows()
        sheet = CharacterSheet.objects.get(pk=self.sheet)
        being = WorshippedBeing.objects.get(pk=self.being)
        if site == "temple":
            TempleDedicationFactory(building_id=self.building, being=being)
        elif site != "none":
            ShrineDetailsFactory(
                feature_instance__room_profile_id=self.profile,
                being_id=self.being if site == "shrine" else self.other,
            )
        if chosen:
            make_chosen(sheet, being)
        holy = site in {"shrine", "temple"}
        spent = favor = heard = 0
        for ap in prayers:
            if holy and spent + ap > 30:
                with self.assertRaises(PrayerApLimit):
                    pray(sheet, being, "[words]", ap=ap)
            else:
                outcome = pray(sheet, being, "  [words]  ", ap=ap)
                heard += 1
                used = ap if holy else 0
                earned = used // 5 * (2 if chosen else 1)
                assert (outcome.ap_spent, outcome.devotion_granted) == (used, earned)
                assert outcome.at_holy_site == holy
                assert outcome.intervention is None
                spent += used
                favor += earned
                assert (outcome.prayer.ap_spent, outcome.prayer.devotion_granted) == (used, earned)
                assert outcome.prayer.text == "[words]"
                assert outcome.prayer.dire_straits == ""
                assert outcome.prayer.room_profile_id == self.profile
            pool = ActionPointPool.objects.filter(character=sheet)
            assert pool.values_list("current", flat=True).get() == 200 - spent
            stored = DevotionStanding.objects.filter(character_sheet=sheet, being=being)
            assert sum(stored.values_list("favor", flat=True)) == favor
            assert Prayer.objects.filter(character_sheet=sheet).count() == heard
        with self.assertRaises(PrayerEmpty):
            pray(sheet, being, "   ")
        assert Prayer.objects.filter(character_sheet=sheet).count() == heard
        # The limit is the week's: a new one takes 30 again.
        advance_game_week()
        assert pray(sheet, being, "[words]", ap=30).ap_spent == (30 if holy else 0)


class TwoGodsAndTheirStories(HypothesisTestCase):
    @settings(max_examples=25)
    @given(
        backwards=st.booleans(),
        again_backwards=st.booleans(),
        valence=st.sampled_from(BeingRelationshipValence.values),
        stories=st.tuples(*[st.sampled_from(["", "[one side]", "[the other]"])] * 2),
    )
    @example(
        backwards=True,
        again_backwards=False,
        valence="rival",
        stories=("[one side]", "[the other]"),
    )
    @example(backwards=False, again_backwards=True, valence="rival", stories=("", ""))
    def test_one_row_a_pair_and_each_god_tells_its_own_side(
        self, backwards: bool, again_backwards: bool, valence: str, stories: tuple[str, str]
    ) -> None:
        forget_rows()
        elder, younger = WorshippedBeingFactory(), WorshippedBeingFactory()
        one, two = (younger, elder) if backwards else (elder, younger)

        row = BeingRelationship.objects.create(
            being_a=one,
            being_b=two,
            valence=valence,
            story_from_a=stories[0],
            story_from_b=stories[1],
        )

        assert (row.being_a_id, row.being_b_id) == (elder.pk, younger.pk)
        assert (row.story_from(one.pk), row.story_from(two.pk)) == stories
        pair = (younger, elder) if again_backwards else (elder, younger)
        for being_a, being_b in (pair, (elder, elder)):
            with self.assertRaises(IntegrityError), transaction.atomic():
                BeingRelationship.objects.create(being_a=being_a, being_b=being_b, valence=valence)
        assert BeingRelationship.objects.count() == 1

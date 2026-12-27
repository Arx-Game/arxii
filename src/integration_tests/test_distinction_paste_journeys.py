"""Journeys for "Add distinctions from a table": staff paste cards, check them, and create them.

The rules every paste keeps are in ``web/admin/CLAUDE.md`` (ruled 2026-09-08): it never updates,
never deletes, never creates a row a card only names, shows a preview before it writes, writes
all or nothing, and is for superusers. What it creates is credited to the person who pasted it.

The Reach holds the Personality category, a few modifier targets, two beginnings, and one card,
Secretive, that already exists. A journey pastes a table, reads the preview, and presses create
with the preview's own digest, as the page does.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.test import tag
from django.urls import reverse
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.models import PlayerData
from integration_tests.builder_pages import BuilderPageCase, StaffPage, page_text
from world.character_creation.constants import LifeStage, OfferArrival, OfferChapter
from world.character_creation.factories import (
    AppearanceSectionFactory,
    BeginningsFactory,
    DistinctionOfferFactory,
    EnemyReasonFactory,
    LifeBeatFactory,
)
from world.character_creation.models import DistinctionOffer, OfferFirstLook
from world.distinctions.factories import DistinctionCategoryFactory, DistinctionFactory
from world.distinctions.models import Distinction, DistinctionEffect
from world.magic.constants import GlimpseTagAxis
from world.magic.factories import GlimpseTagFactory
from world.magic.models import GlimpseTag
from world.mechanics.factories import ModifierTargetFactory
from world.mechanics.models import ModifierTarget
from world.skills.factories import SkillTraitFactory
from world.societies.models import DistinctionPrestigeGrant

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse

OATH = (
    "Oath-Bound | Personality | 5 | 1 | A word given is kept. | Long prose. | +Bonds goals | "
    "personality | *Born to a Household, Underworld"
)
SECRETIVE = (
    "Secretive | Personality | 25 | 1 | What she knows stays. | | +Deception | personality |"
)


class PastingDistinctions(BuilderPageCase):
    tables = (
        Distinction,
        DistinctionEffect,
        DistinctionOffer,
        DistinctionPrestigeGrant,
        ModifierTarget,
        OfferFirstLook,
    )

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        personality = DistinctionCategoryFactory(name="Personality")
        for name in ("bonds_goals", "deception", "menace", "intoxication"):
            ModifierTargetFactory(name=name)
        for name in ("Sailing", "Melee Combat"):
            SkillTraitFactory(name=name)
        for name in ("Born to a Household", "Underworld"):
            BeginningsFactory(name=name)
        EnemyReasonFactory(name="You know what they did")
        AppearanceSectionFactory(name="Frame")
        for stage in (LifeStage.CHILDHOOD, LifeStage.YOUTH):
            LifeBeatFactory(name="Defining Moments", life_stage=stage)
        LifeBeatFactory(name="Past Careers", life_stage=LifeStage.ADULTHOOD)
        for name, axis in (
            ("Wonder", GlimpseTagAxis.TONE),
            ("Crisis", GlimpseTagAxis.TRIGGER),
            ("Public", GlimpseTagAxis.WITNESS),
        ):
            GlimpseTagFactory(name=name, axis=axis)
        DistinctionFactory(
            name="Secretive", slug="secretive", category=personality, cost_per_rank=3
        )
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.url = reverse("admin_distinction_paste")

    def check(self, *rows: str) -> StaffPage:
        """Paste the rows and press check; returns the preview."""
        page = self.open(self.url).fill(text="\n".join(rows))
        return self.refuse(page, action="check")

    def create(self, preview: StaffPage) -> str:
        """Press create on a preview, and return what the page it lands on says."""
        response = self.submit(preview, action="create")
        self.assertEqual(response.status_code, 302, page_text(response.content.decode()))
        return page_text(self.client.get(response.url).content.decode())

    def offers_of(self, name: str) -> list[DistinctionOffer]:
        return list(DistinctionOffer.objects.filter(distinction__name=name).order_by("pk"))

    def test_a_checked_table_becomes_cards_credited_to_the_writer(self) -> None:
        before = self.stored(self.tables)

        preview = self.check(OATH, SECRETIVE)

        self.assertIn("2 row(s) read · 1 to create · 1 skipped · 0 error(s)", preview.text)
        self.assertIn("suggested for Born to a Household", preview.text)
        self.assertIn("slug 'secretive' already exists", preview.text)
        self.assertEqual(self.stored(self.tables), before)

        told = self.create(preview)

        self.assertIn("Created 1 distinction(s), credited to Builder Writer.", told)
        card = Distinction.objects.get(name="Oath-Bound")
        self.assertEqual(
            (card.slug, card.category.name, card.cost_per_rank, card.max_rank, card.description),
            ("oath-bound", "Personality", 5, 1, "Long prose."),
        )
        (effect,) = card.effects.all()
        self.assertEqual((effect.target.name, effect.value_per_rank), ("bonds_goals", 1))
        (offer,) = self.offers_of("Oath-Bound")
        self.assertEqual(
            (offer.chapter, offer.arrives_as, offer.set_openers, offer.player_line),
            (OfferChapter.PERSONALITY, OfferArrival.CHOICE, [], "A word given is kept."),
        )
        offer.full_clean()  # so the card's own page can save it again
        # A leading star marks the pin as that beginning's suggested life (#4865).
        pins = OfferFirstLook.objects.values_list("beginning__name", "preselected")
        self.assertEqual(dict(pins), {"Born to a Household": True, "Underworld": False})
        for row in (card, effect, offer):
            self.assertEqual(row.written_by, self.writer)
        # The card that already existed is never updated, whatever its row said.
        secretive = Distinction.objects.get(name="Secretive")
        self.assertEqual((secretive.cost_per_rank, secretive.effects.count()), (3, 0))
        self.assertEqual(self.offers_of("Secretive"), [])

        again = self.check(OATH, SECRETIVE)
        self.assertIn("0 to create · 2 skipped", again.text)
        self.assert_refused(again, "Nothing to create.", action="create")

    def test_every_way_a_card_is_offered_reads_from_its_token(self) -> None:
        DistinctionFactory(name="Jailbird")
        preview = self.check(
            "Hunted | Personality | 0 | 1 | | | | reason:You know what they did; degree:ruined |",
            "Squeamish | Personality | -5 | 1 | | | | personality; appearance:Frame |",
            "Escape Artist | Personality | 5 | 1 | Locks open. | | | unlocked:Jailbird |",
            "Lap of Luxury | Personality | 15 | 1 | A great house. | | | "
            "beat:childhood/Defining Moments/Treatment; beat:youth/Defining Moments; "
            "beat:Before the Glimpse/past careers |",
            "Stormcalled | Personality | 20 | 1 | The sky answered. | | | glimpse:wonder |",
            "Glimpse Mystery | Personality | 0 | 1 | | | | memory:blacked out; memory:no_memory |",
        )

        self.create(preview)

        choice, bundled = OfferArrival.CHOICE, OfferArrival.BUNDLED
        reason, degree = self.offers_of("Hunted")
        self.assertEqual(
            (reason.chapter, reason.arrives_as, reason.enemy_reason.name),
            (OfferChapter.ENEMY, choice, "You know what they did"),
        )
        self.assertEqual((degree.arrives_as, degree.enemy_degree), (bundled, "ruined"))
        _grid, frame = self.offers_of("Squeamish")
        self.assertEqual(frame.appearance_section.name, "Frame")
        (unlocked,) = self.offers_of("Escape Artist")
        self.assertEqual(
            (unlocked.chapter, unlocked.arrives_as, unlocked.unlocked_by.name),
            (OfferChapter.FINAL_TOUCHES, choice, "Jailbird"),
        )
        # Beats share a name across stages, so the stage picks; the third part is a heading.
        moments, young, careers = self.offers_of("Lap of Luxury")
        self.assertEqual(
            (moments.chapter, moments.beat.life_stage, moments.group),
            (OfferChapter.BACKGROUNDS, LifeStage.CHILDHOOD, "Treatment"),
        )
        self.assertEqual(
            (young.beat.name, young.beat.life_stage), ("Defining Moments", LifeStage.YOUTH)
        )
        self.assertEqual((careers.beat.name, careers.group), ("Past Careers", ""))
        self.assertEqual((moments.arrives_as, careers.arrives_as), (choice, choice))
        self.assertEqual((moments.player_line, moments.written_by), ("A great house.", self.writer))
        (wonder,) = self.offers_of("Stormcalled")
        self.assertEqual(wonder.written_by, self.writer)
        self.assertEqual(
            (wonder.chapter, wonder.arrives_as, wonder.glimpse_tag.name),
            (OfferChapter.GLIMPSE, bundled, "Wonder"),
        )
        memories = [
            (row.glimpse_memory, row.arrives_as) for row in self.offers_of("Glimpse Mystery")
        ]
        self.assertEqual(memories, [("blacked_out", bundled), ("no_memory", bundled)])

    def test_every_effect_a_card_has_reads_from_its_token(self) -> None:
        preview = self.check(
            "Sober | Personality | -5 | 1 | | | -Menace; immune:Intoxication | personality |",
            "Renowned | Personality | 5 | 1 | | | +150 prestige | personality |",
            "Infamous | Personality | -10 | 1 | | | -300 prestige; -Menace | personality |",
            "Rival | Personality | 5 | 1 | | | figure | personality |",
            "Patron | Personality | 5 | 1 | | | figure; -Menace | personality |",
            "Shipboard | Personality | 10 | 1 | | | +10 sailing; +5 melee combat | personality |",
            "Brawler | Personality | 10 | 1 | | | +5 melee_combat | personality |",
        )
        for line in (
            "starts with +150 prestige",
            "asks for a figure's name",
            "makes the modifier target for the Sailing skill",
        ):
            self.assertIn(line, preview.text)
        self.assertFalse(ModifierTarget.objects.filter(name="sailing").exists())

        self.create(preview)

        effects = DistinctionEffect.objects.values_list(
            "distinction__name", "target__name", "value_per_rank", "grants_immunity_to_negative"
        )
        self.assertEqual(
            set(effects),
            {
                ("Sober", "menace", -1, False),
                ("Sober", "intoxication", None, True),
                ("Infamous", "menace", -1, False),
                ("Patron", "menace", -1, False),
                ("Shipboard", "sailing", 10, False),
                ("Shipboard", "melee_combat", 5, False),
                ("Brawler", "melee_combat", 5, False),
            },
        )
        # A skill nothing pointed at yet gets its target, so the bonus reaches its rolls (#4820).
        sailing = ModifierTarget.objects.get(name="sailing")
        self.assertEqual((sailing.category.name, sailing.target_trait.name), ("stat", "Sailing"))
        self.assertEqual(ModifierTarget.objects.filter(name="melee_combat").count(), 1)
        prestige = DistinctionPrestigeGrant.objects.values_list("distinction__name", "amount")
        self.assertEqual(dict(prestige), {"Renowned": 150, "Infamous": -300})
        named = Distinction.objects.filter(asks_figure_name=True).values_list("name", flat=True)
        self.assertEqual(sorted(named), ["Patron", "Rival"])
        again = self.check("Wilderness | Personality | 10 | 1 | | | +10 sailing | personality |")
        self.assertIn("1 to create", again.text)
        self.assertNotIn("makes the modifier target", again.text)

    def test_one_row_that_cannot_be_read_stops_the_whole_table(self) -> None:
        DistinctionOfferFactory(
            distinction=DistinctionFactory(name="Dreadmarked"),
            chapter=OfferChapter.GLIMPSE,
            glimpse_tag=GlimpseTag.objects.get(name="Crisis"),
        )
        beat = "Lap | Personality | 5 | 1 | | | | beat:"
        told_by_row = {
            "Ghost | Nowhere | 5 | 1 | | | | personality |": "unknown category 'Nowhere'",
            "A | Personality | 5 | 1 | | | +Nothing | |": "unknown modifier target 'Nothing'",
            "B | Personality | 5 | 1 | | | | reason:Nobody |": "unknown reason 'Nobody'",
            "C | Personality | 5 | 1 | | | | | Elsewhere": "unknown Beginning 'Elsewhere'",
            "D | Personality | 5 | 1 | | | | unlocked:Nobody |": "unknown card 'Nobody'",
            "E | Personality | 5 | 1 | | | +prestige | |": "a prestige token needs an amount",
            "F | Personality | 5 | 1 | | | +15 prestige; +1 prestige | |": (
                "a card carries one starting prestige"
            ),
            "G | Personality | 0 | 1 | | | | degree:thwarted |": (
                "degree 'thwarted' does not mark the character (ruined or destroy)"
            ),
            "H | Personality | 0 | 1 | | | | personality; personality |": (
                "This card is already in the personality grid."
            ),
            "I | Personality | 0 | 1 | | | | personality:Temperament |": (
                "personality takes no value"
            ),
            "J | Personality | 0 | 1 | | | | devotions |": "'devotions' is not a known opener",
            f"{beat}childhood/Nowhere |": "unknown beat 'Nowhere' in Childhood",
            f"{beat}Defining Moments |": (
                "needs a stage and a name, like beat:childhood/Early Upbringing"
            ),
            f"{beat}midlife/Defining Moments |": "unknown life stage 'midlife'",
            f"{beat}youth/Defining Moments/{'x' * 61} |": "is too long",
            "K | Personality | 0 | 1 | | | | memory:later |": "is not one a card marks",
            "L | Personality | 0 | 1 | | | | glimpse:public |": (
                "an answer to Witness & Secrecy gives no card"
            ),
            "M | Personality | 0 | 1 | | | | glimpse:crisis |": (
                "Crisis already gives Dreadmarked"
            ),
            "N | Personality | 0 | 1 | | | | glimpse:wonder; personality |": (
                "a card the Glimpse gives is offered on no other stage"
            ),
            "O | Personality | 0 | 1 | | | | glimpse:wonder; memory:no memory |": "never both",
            "P | Personality | 0 | 1 | | | | personality |\n"
            "P | Personality | 0 | 1 | | | | personality |": "slug 'p' appears twice",
            "Q | Personality | 0 | 1 | | | | glimpse:wonder |\n"
            "R | Personality | 0 | 1 | | | | glimpse:wonder |": "is given a card twice",
        }
        for row, told in told_by_row.items():
            with self.subTest(row=row):
                preview = self.check(OATH, row)

                self.assertIn(told, preview.text)
                self.assertIn("1 error(s)", preview.text)
                self.assert_refused(
                    preview, "Fix every row that reads error; nothing was created.", action="create"
                )
        # One row says everything that is wrong with it, not only the first thing.
        many = self.check("Ghost | Nowhere | 5 | 1 | | | +Nothing | reason:Nobody | Elsewhere")
        for unknown in (
            "category 'Nowhere'",
            "modifier target 'Nothing'",
            "reason 'Nobody'",
            "Beginning 'Elsewhere'",
        ):
            self.assertIn(f"unknown {unknown}", many.text)

    def test_an_unknown_life_stage_is_answered_with_the_stages(self) -> None:
        midlife = "Lap | Personality | 5 | 1 | | | | beat:midlife/Defining Moments |"

        self.assertIn("(one of childhood", self.check(midlife).text)

    def test_a_database_that_changed_since_the_check_refuses_the_create(self) -> None:
        preview = self.check(OATH)
        DistinctionFactory(name="Oath-Bound", slug="oath-bound")

        self.assert_refused(preview, "changed since the preview; check it again.", action="create")

    @tag("regression")
    def test_a_table_edited_since_the_check_refuses_the_create(self) -> None:
        """Regression for #5675. The page says the confirm refuses when the table changed since
        the preview; an edit to the player line, the description, a heading or the figure mark
        went through unchecked."""
        beat = (
            "Lap | Personality | 5 | 1 | A line. | Prose. | +Menace | beat:youth/Defining Moments"
        )
        edits = {
            "player line": beat.replace("A line.", "Another line."),
            "description": beat.replace("Prose.", "Other prose."),
            "heading": f"{beat}/Rivals",
            "figure": beat.replace("+Menace", "+Menace; figure"),
            "cost": beat.replace("| 5 |", "| 6 |"),
        }
        for changed, edited in edits.items():
            with self.subTest(changed=changed):
                as_checked, as_sent = (row.replace("Lap", changed) for row in (beat, edited))
                preview = self.check(as_checked).fill(text=as_sent)

                self.assert_refused(
                    preview, "changed since the preview; check it again.", action="create"
                )

        # A browser drops the text box's leading blank line; the table is still the same one.
        self.create(self.check("", OATH).fill(text=OATH))
        self.assertTrue(Distinction.objects.filter(name="Oath-Bound").exists())

    def test_a_writer_with_no_contributor_gets_one_named_after_the_account(self) -> None:
        """Owner ruling 2026-11-07 (#5001). The link is made only when rows are written."""
        unlinked = self.make_staff("kestrel_staff")
        self.client.force_login(unlinked)
        preview = self.check(OATH)
        linked = PlayerData.objects.filter(account=unlinked, contributor__isnull=False)

        self.assert_refused(
            self.check(OATH).fill(digest="stale"),
            "changed since the preview; check it again.",
            action="create",
        )
        self.assertFalse(linked.exists())

        self.assertIn("credited to kestrel_staff.", self.create(preview))
        self.assertEqual(
            linked.get().contributor, Distinction.objects.get(name="Oath-Bound").written_by
        )

    def test_an_account_name_already_credited_to_someone_else_is_refused(self) -> None:
        self.link_contributor(self.make_staff("someone_else"), "kestrel_staff")
        self.client.force_login(self.make_staff("kestrel_staff"))

        self.assert_refused(self.check(OATH), "already linked to another account", action="create")

    def test_staff_who_are_not_superusers_cannot_paste(self) -> None:
        preview = self.check(OATH)
        self.client.force_login(self.make_staff("ordinary_staff", superuser=False))

        self.assertEqual(self.client.get(self.url).status_code, 403)
        response: _MonkeyPatchedWSGIResponse = self.submit(preview, action="create")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Distinction.objects.filter(name="Oath-Bound").exists())

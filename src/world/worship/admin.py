from __future__ import annotations

from typing import TYPE_CHECKING

from django.contrib import admin, messages
from django.db.models import Count, Sum
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

from world.admin_utils import OneRowPerFormSet
from world.checks.gm_words import gm_word_difficulty
from world.checks.services import load_difficulty_tables
from world.scenes.action_constants import DifficultyChoice
from world.worship.constants import ADMIN_TABLE_LEVEL, InvocationPieceSource
from world.worship.models import (
    Answer,
    AnswerSacrificeLine,
    BeingFacet,
    BeingNickname,
    BeingRelationship,
    BeingResonance,
    BeingSteward,
    BeingTarotCard,
    ChosenFavorConfig,
    ConsecrationTier,
    DevotionConfig,
    DevotionStanding,
    DivineInterventionConfig,
    FavorInvocation,
    FavorOutcomeAward,
    Miracle,
    MiracleAppliedCondition,
    MiracleDamageProfile,
    MiraclePerformance,
    PendingAnswer,
    Pledge,
    PledgeCredit,
    PledgeDetails,
    Prayer,
    Relic,
    RiteKind,
    ShrineDetails,
    TempleDedication,
    Vision,
    WorshipDeclaration,
    WorshipFeastDay,
    WorshipGrant,
    WorshippedBeing,
    WorshipRite,
    WorshipRitePerformance,
    WorshipRiteTierAward,
    WorshipTradition,
)

if TYPE_CHECKING:
    from world.checks.models import ConsequenceEffect
    from world.checks.services import DifficultyTables


@admin.register(WorshipTradition)
class WorshipTraditionAdmin(admin.ModelAdmin):
    list_display = ("name", "rites_specialization")
    search_fields = ("name",)


class BeingTarotCardInline(admin.TabularInline):
    model = BeingTarotCard
    formset = OneRowPerFormSet
    extra = 0
    autocomplete_fields = ("card",)


class BeingStewardInline(admin.StackedInline):
    """The table that stewards this being (#4333 slice 4): at most one.

    The read-only line beside the table shows what staff check before assigning
    it: the table GM's level, its members, the other beings it stewards, and the
    signs of a god. Saving runs ``BeingSteward.clean``, which refuses a GM below
    Senior and a being that shows a god sign.
    """

    model = BeingSteward
    formset = OneRowPerFormSet
    extra = 0
    max_num = 1
    autocomplete_fields = ("table",)
    fields = ("table", "steward_context")
    readonly_fields = ("steward_context",)
    verbose_name = "Steward"
    verbose_name_plural = "Steward"

    @admin.display(description="Checked before assigning")
    def steward_context(self, obj: BeingSteward | None) -> str:
        if obj is None or obj.pk is None:
            return (
                "Saved with the being. Refused when the table's GM is below Senior, or "
                "when the being shows a sign of a god: a public codex entry, a public "
                "worship declaration naming it (a secret faith does not count), a Chosen "
                "of it outside the table, or a temple dedicated to it."
            )
        from world.worship.steward_services import (  # noqa: PLC0415
            god_signs,
            table_context_line,
        )

        signs = god_signs(obj.being, obj.table)
        sign_text = (
            "Signs of a god: " + " ".join(signs)
            if signs
            else (
                "Signs of a god: none (no public codex entry, no public worship "
                "declarations, no Chosen outside the table, no temple)."
            )
        )
        return f"{table_context_line(obj.table, being=obj.being)} {sign_text}"


def _effect_words(effect: ConsequenceEffect) -> str:
    """One effect of an answer in words: its kind, then the condition it names, if any."""
    kind = effect.get_effect_type_display()
    template = effect.condition_template
    return f"{kind}: {template.name}" if template is not None else kind


def intervention_pool_summary(being: WorshippedBeing) -> SafeString | str:
    """A table of ``being``'s intervention pool rows by tier (#4349), or why there is none."""
    from actions.services import get_effective_consequences  # noqa: PLC0415

    pool = being.intervention_pool if being.pk else None
    if pool is None:
        return "No intervention answers: a roll below Success gives nothing."
    rows = sorted(
        get_effective_consequences(pool), key=lambda row: (row.outcome_tier.success_level, row.pk)
    )
    from world.checks.models import ConsequenceEffect  # noqa: PLC0415

    # Every row's effects and their condition templates in one read, grouped by consequence.
    effects: dict[int, list[ConsequenceEffect]] = {}
    for effect in ConsequenceEffect.objects.filter(
        consequence_id__in=[row.consequence.pk for row in rows]
    ).select_related("condition_template"):
        effects.setdefault(effect.consequence_id, []).append(effect)
    body = format_html_join(
        "",
        "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>",
        (
            (
                row.outcome_tier.name,
                row.label,
                row.weight,
                ", ".join(_effect_words(e) for e in effects.get(row.consequence.pk, []))
                or "None (text only)",
            )
            for row in rows
        ),
    )
    link = reverse("admin:arxii_consequencepool_change", args=[pool.pk])
    return format_html(
        "<table><tr><th>Tier</th><th>Row</th><th>Weight</th><th>Effects</th></tr>{}</table>"
        '<p><a href="{}">Edit pool</a></p>',
        body,
        link,
    )


@admin.register(WorshippedBeing)
class WorshippedBeingAdmin(admin.ModelAdmin):
    list_display = ("name", "tradition", "resonance_pool", "lifetime_worship", "is_active")
    list_filter = ("tradition", "is_active")
    search_fields = ("name",)
    raw_id_fields = ("avatar_sheet",)
    # codex_entry points into the whole CodexEntry corpus — a plain select would
    # render every entry. Same widget MagicProgressionMilestoneAdmin uses against
    # the same CodexEntryAdmin (which declares the required search_fields).
    # invocation_check_type (#4333): the per-being override of the default
    # invocation check; blank uses Devotion config's.
    # intervention_pool (#4349): the consequence pool a divine intervention draws backfires,
    # signs and lesser answers from, with its rows summarised below it.
    autocomplete_fields = ("codex_entry", "invocation_check_type", "intervention_pool")
    readonly_fields = ("intervention_pool_rows", "intervention_miracles")
    filter_horizontal = ("ultimate_techniques",)
    # The tarot link carries an orientation (#4198), so it is a row, not a multi-select.
    # The steward (#4333 slice 4) is a stacked row with its context beside it.
    inlines = (BeingTarotCardInline, BeingStewardInline)

    def get_form(self, request: HttpRequest, obj=None, change: bool = False, **kwargs):
        kwargs["labels"] = {"intervention_pool": "Intervention answers"}
        kwargs["help_texts"] = {
            "intervention_pool": (
                "The consequence pool drawn from when this being's intervention roll lands "
                "below Success. Critical Failure rows are backfires, Failure rows are signs "
                "with no aid, Partial Success rows are lesser answers. One row is drawn by "
                "weight."
            )
        }
        return super().get_form(request, obj, change=change, **kwargs)

    def get_fieldsets(self, request: HttpRequest, obj=None):
        """The intervention fields sit together in their own fieldset, after the rest."""
        own = ("intervention_pool", "intervention_pool_rows", "intervention_miracles")
        rest = [
            (name, {**options, "fields": [f for f in options["fields"] if f not in own]})
            for name, options in super().get_fieldsets(request, obj)
        ]
        return [*rest, ("Divine intervention", {"fields": own})]

    @admin.display(description="Miracles")
    def intervention_miracles(self, obj: WorshippedBeing) -> SafeString | str:
        """The being's active miracles by the lowest result that can bring them."""
        if obj.pk is None:
            return "Save the being to see its miracles."
        miracles = list(
            Miracle.objects.filter(being=obj, is_active=True)
            .select_related("min_outcome_tier")
            .order_by("sort_order", "pk")
        )
        if not miracles:
            return "No miracles."
        tiers: dict[str, list[Miracle]] = {}
        for miracle in miracles:
            name = miracle.min_outcome_tier.name if miracle.min_outcome_tier_id else "Success"
            tiers.setdefault(name, []).append(miracle)
        parts = format_html_join(
            " ",
            "{}: {}.",
            (
                (
                    tier,
                    format_html_join(
                        ", ",
                        '<a href="{}">{}</a>',
                        (
                            (reverse("admin:arxii_miracle_change", args=[m.pk]), m.name)
                            for m in group
                        ),
                    ),
                )
                for tier, group in tiers.items()
            ),
        )
        return format_html(
            '{} <a href="{}?being__id__exact={}">Edit</a>',
            parts,
            reverse("admin:arxii_miracle_changelist"),
            obj.pk,
        )

    @admin.display(description="What the pool holds")
    def intervention_pool_rows(self, obj: WorshippedBeing) -> SafeString | str:
        """The being's intervention pool by result tier: backfires (Critical Failure), signs
        (Failure) and lesser answers (Partial Success), with weights, and a link to edit it."""
        return intervention_pool_summary(obj)


@admin.register(BeingFacet)
class BeingFacetAdmin(admin.ModelAdmin):
    list_display = ("being", "facet", "invocation_ease_points", "earning_bonus_percent")
    list_filter = ("being",)
    search_fields = ("being__name", "facet__name")


def worn_pieces_table(invocation: FavorInvocation) -> SafeString:
    """The GM's invocation detail (#4520): each worn piece that counted, its signals, the
    favored facet that made it count and the ease it gave, as the piece was when the check
    rolled. Never a price."""
    pieces = list(invocation.pieces.prefetch_related("signals"))  # noqa: PREFETCH_STRING - written once, with its row
    if not pieces:
        return format_html("<p>No worn piece, keepsake or Relic counted on this invocation.</p>")
    rows = []
    for piece in pieces:
        signals = list(piece.signals.all())
        if piece.source == InvocationPieceSource.WORN:
            gate = format_html(
                "<td>Favored facet</td><td>{} (the gate; ease {} per point)</td>",
                piece.facet_name,
                piece.ease_per_point,
            )
        else:
            gate = format_html(
                "<td>{}</td><td>ease {} per point</td>",
                piece.get_source_display(),
                piece.ease_per_point,
            )
        rows.append(
            format_html(
                "<tr><td rowspan='{}'>{}</td>{}<td>-</td></tr>",
                len(signals) + 1,
                piece.item_name,
                gate,
            )
        )
        rows.extend(
            format_html(
                "<tr><td>{}</td><td>{}</td><td>{}</td></tr>",
                signal.get_kind_display(),
                signal.detail,
                signal.points,
            )
            for signal in signals
        )
    total_points = sum(piece.points for piece in pieces)
    total_ease = sum(piece.ease for piece in pieces)
    note = format_html(
        "<p>{} points, eased {} before the cap; eased {} on the roll. Roll: {}.</p>",
        total_points,
        total_ease,
        invocation.worn_ease,
        invocation.outcome_tier.name,
    )
    return format_html(
        "<table><thead><tr><th>Piece</th><th>Signal</th><th>Detail</th><th>Points</th></tr>"
        "</thead><tbody>{}</tbody></table>{}",
        format_html_join("", "{}", ((row,) for row in rows)),
        note,
    )


@admin.register(FavorInvocation)
class FavorInvocationAdmin(admin.ModelAdmin):
    """One invocation of a being, read-only (#4333, #4520): the roll and the worn pieces
    that eased it, each with the signals that made it count."""

    list_display = ("character_sheet", "being", "outcome_tier", "worn_ease", "created_at")
    list_filter = ("being", "outcome_tier")
    search_fields = ("being__name", "character_sheet__character__db_key")
    fields = (
        "character_sheet",
        "being",
        "game_week",
        "outcome_tier",
        "bonus",
        "worn_ease",
        "player_line",
        "scene",
        "created_at",
        "worn_pieces",
    )
    readonly_fields = fields
    raw_id_fields = ("character_sheet", "scene")

    @admin.display(description="Worn pieces that counted")
    def worn_pieces(self, obj: FavorInvocation) -> SafeString:
        return worn_pieces_table(obj)

    def has_add_permission(self, request: HttpRequest) -> bool:
        del request
        return False

    def has_change_permission(
        self, request: HttpRequest, obj: FavorInvocation | None = None
    ) -> bool:
        del request, obj
        return False

    def has_delete_permission(
        self, request: HttpRequest, obj: FavorInvocation | None = None
    ) -> bool:
        del request, obj
        return False


@admin.register(BeingResonance)
class BeingResonanceAdmin(admin.ModelAdmin):
    list_display = ("being", "resonance", "tier")
    list_filter = ("being", "tier")
    search_fields = ("being__name", "resonance__name")


@admin.register(BeingNickname)
class BeingNicknameAdmin(admin.ModelAdmin):
    list_display = ("name", "being")
    list_filter = ("being",)
    search_fields = ("being__name", "name")


@admin.register(BeingRelationship)
class BeingRelationshipAdmin(admin.ModelAdmin):
    list_display = ("being_a", "being_b", "valence")
    list_filter = ("valence",)
    search_fields = ("being_a__name", "being_b__name")


@admin.register(WorshipFeastDay)
class WorshipFeastDayAdmin(admin.ModelAdmin):
    list_display = ("name", "being", "ic_month", "ic_day")
    list_filter = ("being",)
    search_fields = ("name", "being__name")


@admin.register(WorshipGrant)
class WorshipGrantAdmin(admin.ModelAdmin):
    list_display = ("being", "amount", "granted_by", "reason", "created_at")
    list_filter = ("being",)
    raw_id_fields = ("granted_by",)


@admin.register(DevotionStanding)
class DevotionStandingAdmin(admin.ModelAdmin):
    list_display = (
        "character_sheet",
        "being",
        "favor",
        "lifetime_favor",
        "valence",
        "established_at",
        "released_at",
    )
    list_filter = ("being", "valence")
    raw_id_fields = ("character_sheet",)


@admin.register(WorshipDeclaration)
class WorshipDeclarationAdmin(admin.ModelAdmin):
    list_display = ("character_sheet", "public_being", "secret_being")
    raw_id_fields = ("character_sheet", "secret")


class MiracleAppliedConditionInline(admin.TabularInline):
    model = MiracleAppliedCondition
    formset = OneRowPerFormSet
    extra = 0


class MiracleDamageProfileInline(admin.TabularInline):
    model = MiracleDamageProfile
    extra = 0


@admin.register(Miracle)
class MiracleAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "being",
        "resonance_pool_cost",
        "intervention_trigger",
        "favor_threshold",
        "min_outcome_tier",
        "is_active",
    )
    list_filter = ("being", "intervention_trigger", "is_active")
    search_fields = ("name",)
    readonly_fields = ("tier_list",)

    def get_form(self, request: HttpRequest, obj=None, change: bool = False, **kwargs):
        kwargs["labels"] = {"resonance_pool_cost": "Worship pool cost"}
        kwargs["help_texts"] = {
            "resonance_pool_cost": ("Taken from the being's worship pool when this miracle fires.")
        }
        return super().get_form(request, obj, change=change, **kwargs)

    inlines = [
        MiracleAppliedConditionInline,
        MiracleDamageProfileInline,
    ]

    @admin.display(description="This being's miracles for this danger")
    def tier_list(self, obj: Miracle) -> SafeString | str:
        """Every active miracle of the being for the same danger, by priority, beside the
        being's intervention pool, so one page shows every result tier (#4349)."""
        if obj.pk is None:
            return "Save the miracle to see the being's tier list."
        siblings = Miracle.objects.filter(
            being=obj.being, intervention_trigger=obj.intervention_trigger, is_active=True
        ).select_related("min_outcome_tier")
        rows = format_html_join(
            "",
            "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>",
            (
                (
                    f"{m.name} (this one)" if m.pk == obj.pk else m.name,
                    m.min_outcome_tier.name if m.min_outcome_tier_id else "Success",
                    m.favor_threshold,
                    m.sort_order,
                    m.resonance_pool_cost,
                )
                for m in siblings.order_by("sort_order", "pk")
            ),
        )
        return format_html(
            "<table><tr><th>Miracle</th><th>Min tier</th><th>Favor</th><th>Sort</th>"
            "<th>Worship pool cost</th></tr>{}</table>{}",
            rows,
            intervention_pool_summary(obj.being),
        )


@admin.register(MiraclePerformance)
class MiraclePerformanceAdmin(admin.ModelAdmin):
    list_display = (
        "miracle",
        "being",
        "target_character",
        "resonance_spent",
        "trigger_event",
        "created_at",
    )
    list_filter = ("being", "trigger_event")
    raw_id_fields = ("target_character", "scene")
    readonly_fields = (
        "miracle",
        "being",
        "target_character",
        "scene",
        "resonance_spent",
        "trigger_event",
        "outcome_tier",
        "created_at",
    )


@admin.register(DivineInterventionConfig)
class DivineInterventionConfigAdmin(admin.ModelAdmin):
    """The divine intervention roll's terms (#4349): a singleton change form.

    Read-only context below the fields: characters who owe favor, active miracles whose own
    favor threshold is above the prayer gate, beings with miracles but no intervention
    answers, and a warning when no invocation check type is set.
    """

    list_display = (
        "favor_threshold",
        "prayer_favor_gate",
        "cooldown_hours",
        "min_pool_for_intervention",
    )

    def get_form(self, request: HttpRequest, obj=None, change: bool = False, **kwargs):
        from world.worship.invocation_services import get_devotion_config  # noqa: PLC0415

        config = get_devotion_config()
        kwargs["labels"] = {"favor_threshold": "Divine intercession threshold"}
        kwargs["help_texts"] = {
            "debt_softening_low_percent": (
                "Owed favor and the minimum wait are cut by this percent when the character's "
                "favor is at or above the low favor-ease threshold (Devotion config, "
                f"{config.favor_ease_low_threshold})."
            ),
            "debt_softening_high_percent": (
                "Used instead at or above the high favor-ease threshold "
                f"({config.favor_ease_high_threshold}). Favor spent, favor owed and the "
                "minimum wait per result are the Intervention spend, Intervention debt and "
                "Intervention wait rows in Devotion config."
            ),
            "min_pool_for_intervention": (
                "A being's worship pool must hold at least this to perform any miracle."
            ),
        }
        return super().get_form(request, obj, change=change, **kwargs)

    readonly_fields = (
        "roll_rule",
        "owing_favor_now",
        "intervention_odds",
        "intervention_costs",
        "miracles_above_the_gate",
        "beings_without_answers",
    )
    fieldsets = (
        (
            "Who may be answered",
            {
                "fields": (
                    "prayer_favor_gate",
                    "favor_threshold",
                    "below_zero_rule",
                    "below_zero_difficulty",
                    "roll_rule",
                )
            },
        ),
        ("Limits", {"fields": ("cooldown_hours", "min_pool_for_intervention")}),
        (
            "Price of an answer",
            {
                "fields": (
                    "debt_softening_low_percent",
                    "debt_softening_high_percent",
                    "owing_favor_now",
                )
            },
        ),
        (
            "Odds and cost at these settings (read only)",
            {"fields": ("intervention_odds", "intervention_costs")},
        ),
        (
            "Context",
            {"fields": ("miracles_above_the_gate", "beings_without_answers")},
        ),
    )

    def has_add_permission(self, request: HttpRequest) -> bool:
        """Never: the changelist creates the one row on first open (``changelist_view``), and
        every admin page asks this for its sidebar's add link, so an existence check here would
        cost a query on every admin page."""
        del request
        return False

    def has_delete_permission(
        self, request: HttpRequest, obj: DivineInterventionConfig | None = None
    ) -> bool:
        del request, obj
        return False

    def changelist_view(self, request: HttpRequest, extra_context=None) -> HttpResponse:
        """The singleton opens its change form, creating the row when there is none."""
        del request, extra_context
        from world.worship.services import get_divine_intervention_config  # noqa: PLC0415

        config = get_divine_intervention_config()
        return HttpResponseRedirect(
            reverse("admin:arxii_divineinterventionconfig_change", args=[config.pk])
        )

    @admin.display(description="The roll")
    def roll_rule(self, obj: DivineInterventionConfig) -> SafeString | str:
        """How the roll is made, and a warning while no invocation check type is set."""
        from world.worship.invocation_services import get_devotion_config  # noqa: PLC0415

        del obj
        text = (
            "Uses the invocation check: the being's invocation check type, else Devotion "
            "config's, at the invocation difficulty (its base, favor eases and favor invocation "
            "modifiers). A character with botch immunity for the Faith check category cannot "
            "backfire."
        )
        if get_devotion_config().invocation_check_type_id is None:
            return format_html(
                "{} <strong>No invocation check type is set in Devotion config: no "
                "intervention can fire.</strong>",
                text,
            )
        return text

    @admin.display(description="Owing favor now")
    def owing_favor_now(self, obj: DivineInterventionConfig) -> str:
        del obj
        rows = (
            DevotionStanding.objects.filter(owed_favor__gt=0)
            .values("being__name")
            .annotate(characters=Count("id"), owed=Sum("owed_favor"))
            .order_by("being__name")
        )
        if not rows:
            return "Nobody owes favor."
        return " | ".join(
            f"{row['being__name']}: {row['characters']} characters, {row['owed']} favor owed"
            for row in rows
        )

    @admin.display(description="Odds by example character, at level 1")
    def intervention_odds(self, obj: DivineInterventionConfig) -> SafeString | str:
        """The chance of each result for four example characters, each row stating the favor,
        invocation modifier and difficulty behind it, read from the real result charts (#4349)."""
        from world.worship.intervention_tables import RESULT_WORDS, odds_rows  # noqa: PLC0415
        from world.worship.invocation_services import get_devotion_config  # noqa: PLC0415

        del obj
        rows = odds_rows()
        if not rows:
            return "No result charts are authored for this roller."
        levels = sorted(RESULT_WORDS)
        head = format_html_join("", "<th>{}</th>", ((RESULT_WORDS[n],) for n in levels))
        body = format_html_join(
            "",
            "<tr><td>{}<br><small>{}</small></td>{}</tr>",
            (
                (
                    row.archetype,
                    row.inputs,
                    format_html_join(
                        "", "<td>{}%</td>", ((row.percents.get(n, 0),) for n in levels)
                    ),
                )
                for row in rows
            ),
        )
        roller = get_devotion_config().odds_reference_roller_points
        return format_html(
            "<table><tr><th>Archetype</th>{}</tr>{}</table>"
            "<p>For a roller of {} points (the reference roller in Devotion config), at the "
            "invocation difficulty. Botch immunity turns a Backfire into Unanswered.</p>",
            head,
            body,
            roller,
        )

    @admin.display(description="What an answer costs")
    def intervention_costs(self, obj: DivineInterventionConfig) -> SafeString | str:
        """Spend, owed favor and wait for each result from the award rows, with the favor
        softening applied at each band (#4349)."""
        del obj
        from world.worship.intervention_tables import cost_rows  # noqa: PLC0415
        from world.worship.invocation_services import get_devotion_config  # noqa: PLC0415
        from world.worship.services import get_divine_intervention_config  # noqa: PLC0415

        config = get_devotion_config()
        cooldown = get_divine_intervention_config().cooldown_hours
        rows = cost_rows()
        if not rows:
            return "No check outcomes are authored."
        low, high = config.favor_ease_low_threshold, config.favor_ease_high_threshold
        bands = (f"below {low}", f"{low} to {high - 1}", f"{high} or more")
        head = format_html_join(
            "",
            "<th>Owed, favor {}</th>",
            ((band,) for band in bands),
        ) + format_html_join("", "<th>Wait (h), favor {}</th>", ((band,) for band in bands))
        body = format_html_join(
            "",
            "<tr><td>{}</td><td>{}</td>{}{}</tr>",
            (
                (
                    row.result,
                    row.spent,
                    format_html_join("", "<td>{}</td>", ((n,) for n in row.owed)),
                    format_html_join("", "<td>{}</td>", ((n,) for n in row.wait_hours)),
                )
                for row in rows
            ),
        )
        return format_html(
            "<table><tr><th>Result</th><th>Favor spent</th>{}</tr>{}</table>"
            "<p>Spent only on a rescue or a bigger miracle. Owed favor and a wait row are "
            "reduced at the favor bands and rounded up; a result with no wait row waits "
            "{} hours.</p>",
            head,
            body,
            cooldown,
        )

    @admin.display(description="Miracles whose own favor threshold is above the gate")
    def miracles_above_the_gate(self, obj: DivineInterventionConfig) -> SafeString | str:
        miracles = Miracle.objects.filter(
            is_active=True, favor_threshold__gt=obj.prayer_favor_gate
        ).select_related("being")
        if not miracles:
            return "None."
        body = format_html_join(
            "",
            '<tr><td><a href="{}">{}</a></td><td>{}</td><td>{}</td></tr>',
            (
                (
                    reverse("admin:arxii_miracle_change", args=[m.pk]),
                    m.name,
                    m.being.name,
                    m.favor_threshold,
                )
                for m in miracles
            ),
        )
        return format_html(
            "<table><tr><th>Miracle</th><th>Being</th><th>Favor threshold</th></tr>{}</table>",
            body,
        )

    @admin.display(description="Beings with miracles but no intervention answers")
    def beings_without_answers(self, obj: DivineInterventionConfig) -> SafeString | str:
        del obj
        beings = WorshippedBeing.objects.filter(
            miracles__is_active=True, intervention_pool__isnull=True
        ).distinct()
        if not beings:
            return "None."
        return format_html_join(
            "",
            '<p><a href="{}">{}</a>: rolls below Success give nothing until a pool is set.</p>',
            ((reverse("admin:arxii_worshippedbeing_change", args=[b.pk]), b.name) for b in beings),
        )


@admin.register(ChosenFavorConfig)
class ChosenFavorConfigAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "anima_recovery_threshold",
        "chosen_distinction",
    )
    readonly_fields = ("chosen_per_being", "anima_recovery_rows")
    autocomplete_fields = ("chosen_distinction",)
    fieldsets = (
        (
            "Anima recovery and ceremony edge",
            {
                "fields": (
                    "anima_recovery_threshold",
                    "anima_recovery_rows",
                    "ceremony_edge_threshold",
                    "ceremony_edge_bonus",
                )
            },
        ),
        (
            "Favor: earning and invocation",
            {"fields": ("chosen_distinction", "chosen_per_being")},
        ),
    )

    def changeform_view(
        self, request: HttpRequest, object_id=None, form_url="", extra_context=None
    ) -> HttpResponse:
        """Opening the page makes sure the two patron favor targets exist (#4341), so staff
        can author the Chosen distinction's effects on them."""
        from world.worship.favor_services import ensure_patron_modifier_targets  # noqa: PLC0415

        ensure_patron_modifier_targets()
        return super().changeform_view(request, object_id, form_url, extra_context)

    def save_model(self, request: HttpRequest, obj: ChosenFavorConfig, form, change: bool) -> None:
        """Saving a new Chosen distinction grants it to every Chosen who lacks it (#4341)."""
        from world.worship.services import grant_chosen_distinction_to_chosen  # noqa: PLC0415

        super().save_model(request, obj, form, change)
        if "chosen_distinction" in form.changed_data:  # noqa: STRING_LITERAL - a form field name
            grants = grant_chosen_distinction_to_chosen(obj)
            if grants.granted:
                self.message_user(
                    request, f"Granted {obj.chosen_distinction} to {grants.granted} Chosen."
                )
            if grants.skipped:
                names = ", ".join(sheet.character.key for sheet in grants.skipped)
                self.message_user(
                    request,
                    f"Not granted to {names}: a distinction they hold excludes "
                    f"{obj.chosen_distinction}.",
                    level=messages.WARNING,
                )

    @admin.display(description="Anima the patron adds")
    def anima_recovery_rows(self, obj: ChosenFavorConfig) -> str:
        """Where the patron's anima is authored: the Chosen anima rows, by ritual result."""
        del obj
        url = reverse("admin:arxii_devotionconfig_changelist")
        return format_html(
            'Set in the <a href="{}">Devotion config</a> award table, as the Chosen anima '
            "rows for each ritual result.",
            url,
        )

    @admin.display(description="Chosen per being")
    def chosen_per_being(self, obj: ChosenFavorConfig) -> str:
        """How many characters each being has as its Chosen (a Chosen patronage, #4341)."""
        from world.worship.favor_services import chosen_standing_q  # noqa: PLC0415

        del obj  # The counts are game-wide; the singleton row is not read.
        rows = (
            DevotionStanding.objects.filter(chosen_standing_q())
            .values("being__name")
            .annotate(count=Count("id"))
            .order_by("being__name")
        )
        if not rows:
            return "No being has a Chosen yet."
        return " · ".join(f"{row['being__name']} {row['count']}" for row in rows)


class FavorOutcomeAwardInline(admin.TabularInline):
    """The outcome-keyed favor terms (#4333): invocation bonuses, closing awards."""

    model = FavorOutcomeAward
    formset = OneRowPerFormSet
    extra = 0
    fields = ("kind", "outcome_tier", "amount")
    ordering = ("kind", "-outcome_tier__success_level")
    verbose_name = "favor outcome award"
    verbose_name_plural = "Favor outcome awards: one table, eight kinds"


#: DevotionConfig's difficulty choice field, relabelled with its points.
_BASE_DIFFICULTY_FIELD = "base_difficulty"
#: The example favor invocation modifier the read-only difficulty table shows.
_EXAMPLE_INVOCATION_MODIFIER = 15


def _band_label(points: int, tables: DifficultyTables) -> str:
    from world.worship.invocation_services import band_for_points  # noqa: PLC0415

    return DifficultyChoice(band_for_points(points, ADMIN_TABLE_LEVEL, tables)).label


def invocation_difficulty_rows(config: DevotionConfig, chosen_ease: int) -> list[list[str]]:
    """The read-only "Resulting invocation difficulty" table (#4333, design 10).

    One row per favor band, one column per kind of character: a stranger, a
    holder of an example +15 favor invocation modifier, a Chosen, and a Chosen
    holding the modifier. Each cell is the difficulty band the eases add up to, with the
    words read at level ``ADMIN_TABLE_LEVEL`` (#5405).
    """
    tables = load_difficulty_tables()
    base = gm_word_difficulty(config.base_difficulty, ADMIN_TABLE_LEVEL, tables)
    floor = gm_word_difficulty(DifficultyChoice.TRIVIAL, ADMIN_TABLE_LEVEL, tables)
    low, high = config.favor_ease_low_threshold, config.favor_ease_high_threshold
    bands = (
        (f"1 to {low - 1}", 0),
        (f"{low} to {high - 1}", config.favor_ease_low_points),
        (f"{high} or more", config.favor_ease_high_points),
    )
    columns = (
        (0, 0),
        (0, _EXAMPLE_INVOCATION_MODIFIER),
        (chosen_ease, 0),
        (chosen_ease, _EXAMPLE_INVOCATION_MODIFIER),
    )
    return [
        [label]
        + [
            _band_label(max(base - favor_ease - chosen - modifier, floor), tables)
            for chosen, modifier in columns
        ]
        for label, favor_ease in bands
    ]


def invocations_last_week() -> str:
    """Invocations in the last finished game week, by surface and by outcome."""
    from world.game_clock.models import GameWeek  # noqa: PLC0415

    week = GameWeek.objects.filter(is_current=False).order_by("-started_at").first()
    if week is None:
        return "No finished game week yet."
    rows = FavorInvocation.objects.filter(game_week=week)
    total = rows.count()
    if not total:
        return "None."
    missions = rows.filter(mission_instance__isnull=False).count()
    outcomes = (
        rows.values("outcome_tier__name", "outcome_tier__success_level")
        .annotate(count=Count("id"))
        .order_by("-outcome_tier__success_level")
    )
    by_outcome = ", ".join(f"{row['outcome_tier__name']} {row['count']}" for row in outcomes)
    return (
        f"{total} (missions {missions}, scene checks and actions {total - missions}). "
        f"Outcomes: {by_outcome}."
    )


@admin.register(DevotionConfig)
class DevotionConfigAdmin(admin.ModelAdmin):
    """The favor terms every character shares (#4333): a singleton change form.

    Read-only context below the awards: the difficulty the eases add up to for a
    stranger, a favor invocation modifier holder and a Chosen at each favor band,
    and last week's invocations by outcome.
    """

    change_form_template = "admin/worship/devotionconfig/change_form.html"
    autocomplete_fields = ("invocation_check_type",)
    readonly_fields = ("eases_rule", "earning_rate_rule")
    inlines = (FavorOutcomeAwardInline,)
    fieldsets = (
        (
            "Invocation check",
            {
                "fields": (
                    "invocation_check_type",
                    "base_difficulty",
                    "eases_rule",
                    ("favor_ease_low_threshold", "favor_ease_low_points"),
                    ("favor_ease_high_threshold", "favor_ease_high_points"),
                    "invocations_per_week",
                )
            },
        ),
        (
            "Earning",
            {
                "fields": (
                    "earning_rate_rule",
                    ("favored_deed_percent", "associated_deed_percent"),
                    "weekly_deed_favor_cap",
                )
            },
        ),
        (
            "Holy-site prayer",
            {
                "description": (
                    "Action points spent praying at a shrine or temple of a being earn base "
                    "favor, then the earning rate. A full week at the limit earns the limit "
                    "divided by the points per favor, rounded down."
                ),
                "fields": ("prayer_ap_per_favor", "prayer_weekly_ap_cap"),
            },
        ),
        (
            "Sacrifices",
            {
                "description": (
                    "A sacrifice is a check eased by what the item means to the character "
                    "who gives it up. No number here reads an item's price."
                ),
                "fields": (
                    "sacrifice_min_carried_days",
                    "sacrifice_carried_days_per_point",
                    "sacrifice_carried_max_points",
                    "maker_tie_max_points",
                    "sacrifice_ease_per_point",
                    "sacrifices_per_week",
                    "odds_reference_roller_points",
                ),
            },
        ),
        (
            "Made and shown",
            {
                "description": (
                    "What a commissioned piece's dedication, lineage and showings add to its "
                    "meaning. No number here reads an item's price or a commission's fee."
                ),
                "fields": (
                    "made_for_max_points",
                    "made_from_max_points",
                    "shown_window_weeks",
                    "shown_engagements_per_point",
                    "shown_max_points",
                ),
            },
        ),
        (
            "Worn pieces and invocations",
            {
                "description": (
                    "What the pieces a character wears do when she calls on a being whose "
                    "favored facet they carry (set per facet on the Being Service builder). "
                    "A piece with no meaning adds nothing, whatever it cost."
                ),
                "fields": (
                    "worn_item_max_points",
                    "worn_items_counted",
                    "resonance_fed_per_point",
                    "resonance_fed_max_points",
                    "invocation_ease_per_keepsake_point",
                    "invocation_meaning_ease_max",
                ),
            },
        ),
        (
            "Keepsakes and trophies",
            {
                "description": (
                    "A keepsake counts by what it stands for, never by the words its keeper "
                    "wrote. A trophy is an item won on a deed, scored by the deed's legend."
                ),
                "fields": (
                    "keepsake_wait_days",
                    "keepsakes_per_character",
                    "keepsake_max_points",
                    "keepsake_deed_legend_per_point",
                    "trophy_legend_per_point",
                    "trophy_max_points",
                ),
            },
        ),
        (
            "Rites and requests",
            {
                "description": (
                    "Items given up during a rite ease its roll. A requested item is a cheap "
                    "item a pledge or rite asks for, set on the Being Service builder."
                ),
                "fields": (
                    "rite_ease_per_point",
                    "rite_items_counted",
                    "requested_item_max_points",
                    "requested_item_max_value",
                ),
            },
        ),
        (
            "What the favor outcome award rows pay",
            {
                "description": (
                    "Officiant: base favor the officiant earns at ceremony finish for their "
                    "Rites result (Partial Success when the officiant made no Rites roll). "
                    "Chosen anima: anima a Chosen's patron adds to their anima ritual for its "
                    "result, when patron favor meets the Chosen favor config threshold; a "
                    "Critical Success ritual already refills anima, so a row for it has no "
                    "effect. Intervention spend: favor a rescue or bigger miracle costs. "
                    "Intervention debt: favor owed after the result, reduced at higher favor "
                    "and rounded up, paid from base favor before the earning rate; the being "
                    "ignores that character's intervention rolls until it is paid (invoking "
                    "still works). Intervention wait: the minimum hours before the next "
                    "intervention roll, reduced at higher favor. A missing row pays 0."
                ),
                "fields": (),
            },
        ),
    )

    @admin.display(description="Eases")
    def eases_rule(self, obj: DevotionConfig) -> str:
        del obj
        return (
            "All eases add as points. The difficulty never drops below Trivial. "
            "The Chosen ease is on Chosen favor config; favor invocation modifiers come "
            "from the modifier system."
        )

    @admin.display(description="Earning rate")
    def earning_rate_rule(self, obj: DevotionConfig) -> str:
        del obj
        return (
            "100% plus additive bonuses: the Chosen bonus (Chosen favor config) and favor "
            "earning modifiers (modifier system). Every favor a character earns with a "
            "being is scaled by it."
        )

    def formfield_for_choice_field(self, db_field, request, **kwargs):
        """Show each difficulty band with its points at level ``ADMIN_TABLE_LEVEL``."""
        if db_field.name == _BASE_DIFFICULTY_FIELD:
            tables = load_difficulty_tables()
            kwargs["choices"] = [
                (value, f"{label} ({gm_word_difficulty(value, ADMIN_TABLE_LEVEL, tables)} points)")
                for value, label in DifficultyChoice.choices
            ]
        return super().formfield_for_choice_field(db_field, request, **kwargs)

    def has_add_permission(self, request: HttpRequest) -> bool:
        del request
        return not DevotionConfig.objects.cached_exists()

    def has_delete_permission(
        self, request: HttpRequest, obj: DevotionConfig | None = None
    ) -> bool:
        del request, obj  # The singleton is never deleted.
        return False

    def changelist_view(
        self, request: HttpRequest, extra_context: dict | None = None
    ) -> HttpResponse:
        """The singleton has no list: open its one row (creating it if needed)."""
        from world.worship.invocation_services import get_devotion_config  # noqa: PLC0415

        del request, extra_context
        config = get_devotion_config()
        return HttpResponseRedirect(reverse("admin:arxii_devotionconfig_change", args=(config.pk,)))

    def render_change_form(  # noqa: PLR0913 - Django's own signature
        self, request, context, add=False, change=False, form_url="", obj=None
    ):
        """Adds the read-only difficulty table and last week's counts."""
        from world.mechanics.constants import FAVOR_INVOCATION_CATEGORY_NAME  # noqa: PLC0415
        from world.worship.favor_services import (  # noqa: PLC0415
            chosen_distinction_patron_value,
        )

        if obj is not None:
            context["difficulty_headers"] = (
                "Favor",
                "Stranger",
                f"+{_EXAMPLE_INVOCATION_MODIFIER} invocation modifier",
                "Chosen",
                f"Chosen and +{_EXAMPLE_INVOCATION_MODIFIER} modifier",
            )
            context["difficulty_rows"] = invocation_difficulty_rows(
                obj, chosen_distinction_patron_value(FAVOR_INVOCATION_CATEGORY_NAME)
            )
            context["invocations_last_week"] = invocations_last_week()
            context["odds_rows"] = sacrifice_odds_rows()
        return super().render_change_form(
            request, context, add=add, change=change, form_url=form_url, obj=obj
        )


def sacrifice_odds_rows() -> list[tuple[str, str, str, str]]:
    """Rows for the Devotion config's read-only "Odds at these settings" table: for a
    reference roller, the meaning points, the difficulty, each outcome's chance and the
    Success-or-better total, all read from the real result charts (#4500)."""
    from world.worship.sacrifice_services import sacrifice_odds_bands  # noqa: PLC0415

    rows = []
    for band in sacrifice_odds_bands():
        if band.last_points is None:
            label = f"{band.first_points} or more points"
        elif band.last_points == band.first_points:
            label = f"{band.first_points} point{'s' if band.first_points != 1 else ''}"
        else:
            label = f"{band.first_points} to {band.last_points} points"
        odds = band.odds
        chances = ", ".join(f"{line.percent}% {line.outcome_name}" for line in odds.lines)
        rows.append((label, str(odds.difficulty_points), chances, f"{odds.success_or_better}%"))
    return rows


@admin.register(RiteKind)
class RiteKindAdmin(admin.ModelAdmin):
    list_display = ("name", "tier")
    list_filter = ("tier",)
    search_fields = ("name",)


@admin.register(WorshipRite)
class WorshipRiteAdmin(admin.ModelAdmin):
    list_display = ("name", "being", "kind", "check_type", "resonance", "is_active")
    list_filter = ("kind__tier", "is_active")
    search_fields = ("name", "being__name")
    autocomplete_fields = ("being", "check_type")
    raw_id_fields = ("resonance",)


@admin.register(WorshipRiteTierAward)
class WorshipRiteTierAwardAdmin(admin.ModelAdmin):
    list_display = ("tier", "outcome_tier", "resonance_amount", "favor_amount")
    list_filter = ("tier",)


@admin.register(WorshipRitePerformance)
class WorshipRitePerformanceAdmin(admin.ModelAdmin):
    list_display = (
        "character_sheet",
        "rite",
        "outcome_tier",
        "resonance_granted",
        "favor_granted",
        "performed_at",
    )
    list_filter = ("rite__kind__tier",)
    raw_id_fields = ("character_sheet", "rite", "game_week", "scene", "ceremony")


@admin.register(Relic)
class RelicAdmin(admin.ModelAdmin):
    list_display = ("item_instance", "being", "invocation_points", "created_at")
    search_fields = ("being__name", "item_instance__custom_name", "item_instance__template__name")
    autocomplete_fields = ("being",)
    raw_id_fields = ("item_instance",)
    fields = ("being", "item_instance", "invocation_points", "lore")


@admin.register(ShrineDetails)
class ShrineDetailsAdmin(admin.ModelAdmin):
    list_display = ("feature_instance", "being", "consecration_points", "created_at")
    search_fields = ("being__name",)
    autocomplete_fields = ("being",)
    raw_id_fields = ("feature_instance", "founder_character_sheet")


@admin.register(TempleDedication)
class TempleDedicationAdmin(admin.ModelAdmin):
    list_display = ("building", "being", "consecration_points", "dedicated_at", "dissolved_at")
    list_filter = ("being",)
    search_fields = ("being__name", "building__area__name")
    autocomplete_fields = ("being",)
    raw_id_fields = ("building", "founder_character_sheet")


@admin.register(ConsecrationTier)
class ConsecrationTierAdmin(admin.ModelAdmin):
    list_display = ("scope", "name", "min_points", "bonus_percent")
    list_filter = ("scope",)


@admin.register(Prayer)
class PrayerAdmin(admin.ModelAdmin):
    """The freeform channel staff read (#3779): newest first, answerable from the vision admin."""

    list_display = (
        "prayed_at",
        "character_sheet",
        "being",
        "ap_spent",
        "devotion_granted",
        "dire_straits",
        "intervention",
    )
    list_filter = ("being", "dire_straits")
    search_fields = ("text", "character_sheet__character__db_key", "being__name")
    autocomplete_fields = ("being",)
    raw_id_fields = ("character_sheet", "room_profile", "game_week", "intervention")
    readonly_fields = ("prayed_at",)


@admin.register(Vision)
class VisionAdmin(admin.ModelAdmin):
    list_display = ("sent_at", "recipient", "being", "reveal_source", "sent_by", "prayer")
    list_filter = ("being", "reveal_source")
    search_fields = ("body", "recipient__character__db_key", "being__name")
    autocomplete_fields = ("being",)
    raw_id_fields = ("recipient", "sent_by", "prayer", "clue", "episode", "message")
    readonly_fields = ("sent_at", "resonance_spent")


@admin.register(Pledge)
class PledgeAdmin(admin.ModelAdmin):
    """Pledge types (#4333 slice 2), listed here and written on the Being Service
    builder: the one place a staff-owned being's pledge types are authored (Ruling 8).
    The change form's object tool opens the being's builder."""

    list_display = ("name", "being", "favor_target", "span_weeks", "closing_rite", "is_active")
    list_filter = ("being", "is_active")
    search_fields = ("name", "being__name")
    readonly_fields = (
        "being",
        "name",
        "description",
        "favor_target",
        "span_weeks",
        "closing_rite",
        "is_active",
        "service_builder",
    )
    fields = readonly_fields

    @admin.display(description="Edit")
    def service_builder(self, obj: Pledge) -> str:
        from django.utils.html import format_html  # noqa: PLC0415

        url = reverse("admin_being_service", args=[obj.being_id])
        return format_html('<a href="{}">Open the Being Service builder</a>', url)

    def has_add_permission(self, request: HttpRequest) -> bool:
        del request
        return False


class PledgeCreditInline(admin.TabularInline):
    model = PledgeCredit
    extra = 0
    can_delete = False
    fields = ("source", "base", "earning_rate_percent", "credited", "game_week", "created_at")
    readonly_fields = fields

    def has_add_permission(self, request: HttpRequest, obj=None) -> bool:
        del request, obj
        return False


@admin.register(PledgeDetails)
class PledgeDetailsAdmin(admin.ModelAdmin):
    """Characters' pledges (#4333 slice 2), read-only: each one's credits, attempts
    and closing rite. Pledges are opened, credited and closed only through play."""

    list_display = ("character_sheet", "pledge", "project", "close_attempts", "created_at")
    list_filter = ("pledge__being",)
    raw_id_fields = ("character_sheet", "project", "prayer", "closing_performance")
    readonly_fields = (
        "project",
        "character_sheet",
        "pledge",
        "prayer",
        "closing_performance",
        "close_attempts",
        "created_at",
    )
    inlines = (PledgeCreditInline,)

    def has_add_permission(self, request: HttpRequest) -> bool:
        del request
        return False


class AnswerSacrificeLineInline(admin.TabularInline):
    model = AnswerSacrificeLine
    formset = OneRowPerFormSet
    extra = 0
    fields = ("facet", "text")
    readonly_fields = fields

    def has_add_permission(self, request: HttpRequest, obj=None) -> bool:
        del request, obj
        return False


@admin.register(Answer)
class AnswerAdmin(admin.ModelAdmin):
    """Answers (#4333 slice 3), listed here and written on the Answer builder: the one
    place a staff-owned being's answers are authored (Ruling 8). The change form is
    read-only and opens the builder at the answer's cell. Registered so the builder's
    clue and pool pickers can use admin's autocomplete for this model's fields."""

    list_display = ("being", "pledge", "outcome_tier", "weight", "conceals_source", "is_active")
    list_filter = ("being", "outcome_tier", "is_active")
    search_fields = ("being__name", "pledge__name", "delay_text", "answer_text")
    raw_id_fields = ("fact_clue", "cost_pool", "follow_up_clue")
    readonly_fields = (
        "being",
        "pledge",
        "outcome_tier",
        "delay_text",
        "answer_text",
        "fact_text",
        "fact_clue",
        "cost_text",
        "cost_pool",
        "follow_up_text",
        "follow_up_clue",
        "onlooker_line",
        "conceals_source",
        "weight",
        "is_active",
        "answer_builder",
    )
    fields = readonly_fields
    inlines = (AnswerSacrificeLineInline,)

    @admin.display(description="Edit")
    def answer_builder(self, obj: Answer) -> str:
        from urllib.parse import urlencode  # noqa: PLC0415

        from django.utils.html import format_html  # noqa: PLC0415

        query = urlencode(
            {
                "pledge": obj.pledge_id or "none",
                "tier": obj.outcome_tier_id,
                "answer": obj.pk,
            }
        )
        url = f"{reverse('admin_answer_builder', args=[obj.being_id])}?{query}"
        return format_html('<a href="{}">Open the Answer builder</a>', url)

    def has_add_permission(self, request: HttpRequest) -> bool:
        del request
        return False


@admin.register(PendingAnswer)
class PendingAnswerAdmin(admin.ModelAdmin):
    """Answers held until the being's worship pool can pay (#4333 slice 3), read-only.
    The daily tick delivers them; staff see them here and on the being's dashboard."""

    list_display = ("character_sheet", "answer", "pledge_details", "created_at")
    list_filter = ("answer__being",)
    raw_id_fields = ("character_sheet", "answer", "pledge_details")
    readonly_fields = ("character_sheet", "answer", "pledge_details", "created_at")
    fields = readonly_fields

    def has_add_permission(self, request: HttpRequest) -> bool:
        del request
        return False

    def has_change_permission(self, request: HttpRequest, obj=None) -> bool:
        del request, obj
        return False

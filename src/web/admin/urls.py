"""Admin URL configuration."""

from django.urls import path
from django.views.generic import RedirectView

from web.admin import arx_admin_site
from web.admin.answer_builder.views import (
    answer_builder,
    answer_builder_delete,
    answer_builder_review,
)
from web.admin.authoring.views import (
    authoring_dashboard,
    authoring_editor,
    authoring_editor_credit,
    authoring_editor_review,
    authoring_editor_save,
    authoring_mentions_fragment,
    authoring_placeholder_marks,
    authoring_queue_fragment,
    authoring_reference,
    authoring_related_fragment,
    authoring_setup,
    authoring_stats_fragment,
)
from web.admin.being_service.views import being_service, being_service_review
from web.admin.combo_map.views import (
    combo_map_condition,
    combo_map_condition_pick,
    combo_map_property,
    combo_map_property_pick,
)
from web.admin.content_conflict_views import (
    content_conflict_detail,
    content_conflict_resolve,
    content_conflicts,
)
from web.admin.content_export_views import content_export_preview, content_export_run
from web.admin.content_load_views import content_load_confirm, content_load_run
from web.admin.content_push_views import content_push_preview, content_push_run
from web.admin.content_row_export_views import (
    content_export_row,
    content_export_row_confirm,
    content_export_row_diff,
)
from web.admin.content_session_views import (
    content_session,
    content_session_discard,
    content_session_pr,
)
from web.admin.default_rows_views import default_rows
from web.admin.distinction_builder.paste import distinction_paste
from web.admin.distinction_builder.views import (
    distinction_builder,
    distinction_builder_pick,
    distinction_builder_review,
)
from web.admin.faction_rules.views import organization_faction_rules, society_faction_rules
from web.admin.fighting_style_views import fighting_styles
from web.admin.game_setup_views import game_setup
from web.admin.import_hub.grid import grid_paste
from web.admin.import_hub.place_names import place_name_paste
from web.admin.import_hub.views import import_hub
from web.admin.kit_view.views import kit_view, kit_view_pick
from web.admin.power_builder.views import (
    power_builder,
    power_builder_pick,
    power_builder_review,
)
from web.admin.seed_views import seed_confirm, seed_run
from web.admin.soulfray_builder.views import (
    soulfray_builder,
    soulfray_builder_index,
    soulfray_builder_pick,
    soulfray_builder_review,
)
from web.admin.sphinx_views import sphinx_audit
from web.admin.standoff_placement.views import beat_line_placement, mission_line_placement
from web.admin.standoff_profile.views import standoff_profile
from web.admin.starter_technique_views import starter_techniques
from web.admin.tradition_slate.views import (
    tradition_slate,
    tradition_slate_pick,
    tradition_slate_review,
)
from web.admin.trial_builder.views import (
    trial_builder,
    trial_builder_check,
    trial_builder_delete,
    trial_builder_index,
)
from web.admin.tuning.combat_content_views import combat_content
from web.admin.tuning.ops_views import (
    ops_dashboard,
    ops_economy_fragment,
    ops_progression_fragment,
    ops_reports_fragment,
    ops_required_content_fragment,
    ops_story_fragment,
    ops_tech_fragment,
)
from web.admin.tuning.views import (
    tuning_capabilities_fragment,
    tuning_checks_fragment,
    tuning_conditions_fragment,
    tuning_consequences_fragment,
    tuning_dashboard,
    tuning_scaling_fragment,
    tuning_simulation_fragment,
    tuning_techniques_fragment,
)
from web.admin.upbringing_builder.views import (
    upbringing_builder,
    upbringing_builder_pick,
    upbringing_builder_preview,
    upbringing_builder_review,
)
from web.admin.views import (
    export_data,
    export_preview,
    import_execute,
    import_upload,
    is_model_excluded,
    is_model_pinned,
    toggle_export_exclusion,
    toggle_pin_model,
)
from web.admin.volatile_kind_builder.views import volatile_kind, volatile_kind_pick
from web.admin.vow_builder.views import vow_builder, vow_builder_pick, vow_builder_review

urlpatterns = [
    path("_pin/", toggle_pin_model, name="admin_toggle_pin"),
    path("_pinned/", is_model_pinned, name="admin_is_pinned"),
    path("_exclude/", toggle_export_exclusion, name="admin_toggle_exclude"),
    path("_excluded/", is_model_excluded, name="admin_is_excluded"),
    path("_export/", export_data, name="admin_export_data"),
    path("_export_preview/", export_preview, name="admin_export_preview"),
    path("_import/", import_hub, name="admin_import_hub"),
    path("_import/grid/", grid_paste, name="admin_grid_paste"),
    path("_import/place_names/", place_name_paste, name="admin_place_name_paste"),
    path("_import_upload/", import_upload, name="admin_import_upload"),
    path("_import_execute/", import_execute, name="admin_import_execute"),
    path("_seed/", seed_confirm, name="admin_seed"),
    path("_seed_run/", seed_run, name="admin_seed_run"),
    path("_default_rows/", default_rows, name="admin_default_rows"),
    path("_fighting_styles/", fighting_styles, name="admin_fighting_styles"),
    path("_starter_techniques/", starter_techniques, name="admin_starter_techniques"),
    path("_content_load/", content_load_confirm, name="admin_content_load"),
    path("_content_load_run/", content_load_run, name="admin_content_load_run"),
    path("_content_conflicts/", content_conflicts, name="admin_content_conflicts"),
    path(
        "_content_conflict/",
        content_conflict_detail,
        name="admin_content_conflict_detail",
    ),
    path(
        "_content_conflict_resolve/",
        content_conflict_resolve,
        name="admin_content_conflict_resolve",
    ),
    path(
        "_content_export_row/",
        content_export_row,
        name="admin_content_export_row",
    ),
    path(
        "_content_export_row_diff/",
        content_export_row_diff,
        name="admin_content_export_row_diff",
    ),
    path(
        "_content_export_row_confirm/",
        content_export_row_confirm,
        name="admin_content_export_row_confirm",
    ),
    path("_content_session/", content_session, name="admin_content_session"),
    path("_content_session_pr/", content_session_pr, name="admin_content_session_pr"),
    path(
        "_content_session_discard/",
        content_session_discard,
        name="admin_content_session_discard",
    ),
    path(
        "_content_export/",
        content_export_preview,
        name="admin_content_export",
    ),
    path(
        "_content_export_run/",
        content_export_run,
        name="admin_content_export_run",
    ),
    path(
        "_content_push/",
        content_push_preview,
        name="admin_content_push",
    ),
    path(
        "_content_push_run/",
        content_push_run,
        name="admin_content_push_run",
    ),
    path("_game_setup/", game_setup, name="admin_game_setup"),
    path("_sphinx/", sphinx_audit, name="admin_sphinx_audit"),
    path("_tuning/", tuning_dashboard, name="admin_tuning"),
    path("_tuning/checks/", tuning_checks_fragment, name="admin_tuning_checks"),
    path("_tuning/consequences/", tuning_consequences_fragment, name="admin_tuning_consequences"),
    path("_tuning/conditions/", tuning_conditions_fragment, name="admin_tuning_conditions"),
    path("_tuning/simulation/", tuning_simulation_fragment, name="admin_tuning_simulation"),
    path("_tuning/techniques/", tuning_techniques_fragment, name="admin_tuning_techniques"),
    path("_tuning/capabilities/", tuning_capabilities_fragment, name="admin_tuning_capabilities"),
    path("_tuning/scaling/", tuning_scaling_fragment, name="admin_tuning_scaling"),
    path("_ops/", ops_dashboard, name="admin_ops"),
    path(
        "_ops/required-content/",
        ops_required_content_fragment,
        name="admin_ops_required_content",
    ),
    path("_ops/progression/", ops_progression_fragment, name="admin_ops_progression"),
    path("_ops/economy/", ops_economy_fragment, name="admin_ops_economy"),
    path("_ops/story/", ops_story_fragment, name="admin_ops_story"),
    path("_ops/reports/", ops_reports_fragment, name="admin_ops_reports"),
    path("_ops/tech/", ops_tech_fragment, name="admin_ops_tech"),
    path("_combat_content/", combat_content, name="admin_combat_content"),
    path("_authoring/", authoring_dashboard, name="admin_authoring"),
    path("_authoring/stats/", authoring_stats_fragment, name="admin_authoring_stats"),
    path("_authoring/queue/", authoring_queue_fragment, name="admin_authoring_queue"),
    path("_authoring/editor/", authoring_editor, name="admin_authoring_editor"),
    path("_authoring/editor/save/", authoring_editor_save, name="admin_authoring_editor_save"),
    path(
        "_authoring/editor/credit/",
        authoring_editor_credit,
        name="admin_authoring_editor_credit",
    ),
    path(
        "_authoring/editor/review/",
        authoring_editor_review,
        name="admin_authoring_editor_review",
    ),
    path(
        "_authoring/placeholder-marks/",
        authoring_placeholder_marks,
        name="admin_authoring_placeholder_marks",
    ),
    path("_authoring/setup/", authoring_setup, name="admin_authoring_setup"),
    path("_authoring/related/", authoring_related_fragment, name="admin_authoring_related"),
    path("_authoring/mentions/", authoring_mentions_fragment, name="admin_authoring_mentions"),
    path("_authoring/reference/", authoring_reference, name="admin_authoring_reference"),
    # The bare address has no page of its own; send it to the Builders panel,
    # which picks an Upbringing, rather than the admin catch-all 404 (#4037).
    path(
        "_upbringing_builder/",
        RedirectView.as_view(pattern_name="admin_authoring", permanent=False),
        name="admin_upbringing_builder_index",
    ),
    path("_upbringing_builder/new/", upbringing_builder, name="admin_upbringing_builder_new"),
    path(
        "_upbringing_builder/pick/",
        upbringing_builder_pick,
        name="admin_upbringing_builder_pick",
    ),
    path("_upbringing_builder/<int:pk>/", upbringing_builder, name="admin_upbringing_builder"),
    path(
        "_upbringing_builder/<int:pk>/review/",
        upbringing_builder_review,
        name="admin_upbringing_builder_review",
    ),
    path(
        "_upbringing_builder/<int:pk>/preview/",
        upbringing_builder_preview,
        name="admin_upbringing_builder_preview",
    ),
    path(
        "_tradition_slate/pick/",
        tradition_slate_pick,
        name="admin_tradition_slate_pick",
    ),
    path(
        "_tradition_slate/<int:beginning_pk>/",
        tradition_slate,
        name="admin_tradition_slate",
    ),
    path(
        "_tradition_slate/<int:beginning_pk>/review/",
        tradition_slate_review,
        name="admin_tradition_slate_review",
    ),
    path("_distinction_builder/new/", distinction_builder, name="admin_distinction_builder_new"),
    path("_distinction_builder/paste/", distinction_paste, name="admin_distinction_paste"),
    path(
        "_distinction_builder/pick/",
        distinction_builder_pick,
        name="admin_distinction_builder_pick",
    ),
    path("_distinction_builder/<int:pk>/", distinction_builder, name="admin_distinction_builder"),
    path(
        "_distinction_builder/<int:pk>/review/",
        distinction_builder_review,
        name="admin_distinction_builder_review",
    ),
    path("_vow_builder/pick/", vow_builder_pick, name="admin_vow_builder_pick"),
    path("_vow_builder/<int:pk>/", vow_builder, name="admin_vow_builder"),
    path("_vow_builder/<int:pk>/review/", vow_builder_review, name="admin_vow_builder_review"),
    path("_power_builder/pick/", power_builder_pick, name="admin_power_builder_pick"),
    path("_power_builder/new/", power_builder, name="admin_power_builder_new"),
    path("_power_builder/<int:pk>/", power_builder, name="admin_power_builder"),
    path(
        "_power_builder/<int:pk>/review/",
        power_builder_review,
        name="admin_power_builder_review",
    ),
    path(
        "_combo_map/property/pick/",
        combo_map_property_pick,
        name="admin_combo_map_property_pick",
    ),
    path("_combo_map/property/<int:pk>/", combo_map_property, name="admin_combo_map_property"),
    path(
        "_combo_map/condition/pick/",
        combo_map_condition_pick,
        name="admin_combo_map_condition_pick",
    ),
    path("_combo_map/condition/<int:pk>/", combo_map_condition, name="admin_combo_map_condition"),
    path("_kit_view/pick/", kit_view_pick, name="admin_kit_view_pick"),
    path("_kit_view/<int:sheet_pk>/", kit_view, name="admin_kit_view"),
    path(
        "_standoff_profile/<int:template_pk>/",
        standoff_profile,
        name="admin_standoff_profile",
    ),
    path("_being_service/<int:being_pk>/", being_service, name="admin_being_service"),
    path(
        "_being_service/<int:being_pk>/review/",
        being_service_review,
        name="admin_being_service_review",
    ),
    path("_being_answers/<int:being_pk>/", answer_builder, name="admin_answer_builder"),
    path(
        "_being_answers/<int:being_pk>/review/<int:answer_pk>/",
        answer_builder_review,
        name="admin_answer_builder_review",
    ),
    path(
        "_being_answers/<int:being_pk>/delete/<int:answer_pk>/",
        answer_builder_delete,
        name="admin_answer_builder_delete",
    ),
    path(
        "_faction_rules/organization/<int:org_pk>/",
        organization_faction_rules,
        name="admin_faction_rules_organization",
    ),
    path(
        "_faction_rules/society/<int:society_pk>/",
        society_faction_rules,
        name="admin_faction_rules_society",
    ),
    path("_placement/beat/<int:line_pk>/", beat_line_placement, name="admin_placement_beat"),
    path(
        "_placement/mission/<int:line_pk>/",
        mission_line_placement,
        name="admin_placement_mission",
    ),
    path("_soulfray_builder/", soulfray_builder_index, name="admin_soulfray_builder_index"),
    path(
        "_soulfray_builder/pick/",
        soulfray_builder_pick,
        name="admin_soulfray_builder_pick",
    ),
    path(
        "_soulfray_builder/<int:stage_pk>/",
        soulfray_builder,
        name="admin_soulfray_builder",
    ),
    path(
        "_soulfray_builder/<int:stage_pk>/review/",
        soulfray_builder_review,
        name="admin_soulfray_builder_review",
    ),
    path("_volatile_kind/pick/", volatile_kind_pick, name="admin_volatile_kind_pick"),
    path("_volatile_kind/new/", volatile_kind, name="admin_volatile_kind_new"),
    path("_volatile_kind/<int:property_pk>/", volatile_kind, name="admin_volatile_kind"),
    path("_trial_builder/", trial_builder_index, name="admin_trial_builder_index"),
    path("_trial_builder/<int:option_pk>/", trial_builder, name="admin_trial_builder"),
    path(
        "_trial_builder/<int:option_pk>/check/",
        trial_builder_check,
        name="admin_trial_builder_check",
    ),
    path(
        "_trial_builder/<int:option_pk>/delete/",
        trial_builder_delete,
        name="admin_trial_builder_delete",
    ),
    path("", arx_admin_site.urls),
]

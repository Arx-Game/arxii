"""Project URL configuration."""

from django.urls import include, path, re_path
from django.views.generic import RedirectView

from web.views import FrontendAppView, PasswordChangeDiscoveryView, SecurityTxtView

urlpatterns = [
    # Password managers discover this standard endpoint and follow its redirect
    # to the authenticated account password form.
    path(
        ".well-known/change-password",
        PasswordChangeDiscoveryView.as_view(),
        name="well-known-change-password",
    ),
    # RFC 9116 vulnerability disclosure metadata.
    path(".well-known/security.txt", SecurityTxtView.as_view(), name="well-known-security"),
    path("api/", include("web.api.urls")),
    path("api/roster/", include("world.roster.urls")),
    path("api/tidings/", include("world.tidings.urls")),
    path("api/character-creation/", include("world.character_creation.urls")),
    path("api/traits/", include("world.traits.urls")),
    path("api/magic/", include("world.magic.urls")),
    path("api/goals/", include("world.goals.urls")),
    path("api/quirks/", include("world.quirks.urls")),
    path("api/help/", include("world.help.urls")),
    path("api/conditions/", include("world.conditions.urls")),
    path("api/distinctions/", include("world.distinctions.urls")),
    path("api/skills/", include("world.skills.urls")),
    path("api/species/", include("world.species.urls")),
    path("api/classes/", include("world.classes.urls")),
    path("api/items/", include("world.items.urls")),
    path("api/covenants/", include("world.covenants.urls")),
    path("api/codex/", include("world.codex.urls")),
    path("api/character-sheets/", include("world.character_sheets.urls")),
    path("api/achievements/", include("world.achievements.urls")),
    path("api/missions/", include("world.missions.urls")),
    path("api/npc-services/", include("world.npc_services.urls")),
    path("api/tasking/", include("world.tasking.urls")),
    path("api/tavern-games/", include("world.tavern_games.urls")),
    path("api/journals/", include("world.journals.urls", namespace="journals")),
    path("api/clock/", include("world.game_clock.urls")),
    path("api/weather/", include("world.weather.urls")),
    path("api/locations/", include("world.locations.urls")),
    path("api/currency/", include("world.currency.urls")),
    path("api/events/", include("world.events.urls")),
    path("api/combat/", include("world.combat.urls")),
    path("api/secrets/", include("world.secrets.urls", namespace="secrets")),
    path("api/justice/", include("world.justice.urls")),
    path("api/clues/", include("world.clues.urls")),
    path("api/fatigue/", include("world.fatigue.urls")),
    path("api/flows/", include("flows.urls")),
    path("api/agriculture/", include("world.agriculture.urls")),
    path("api/vitals/", include("world.vitals.urls")),
    path("api/dreams/", include("world.dreams.urls")),
    path("api/action-points/", include("world.action_points.urls")),
    path("api/areas/", include("world.areas.urls")),
    path("api/world-builder/", include("world.areas.builder_urls")),
    path("api/almanach/", include("world.societies.houses.almanach_urls")),
    path("api/battles/", include("world.battles.urls")),
    path("api/player-submissions/", include("world.player_submissions.urls")),
    path("api/room-features/", include("world.room_features.urls")),
    path("api/staff-inbox/", include("world.staff_inbox.urls")),
    path("api/consent/", include("world.consent.urls")),
    path("api/boundaries/", include("world.boundaries.urls")),
    path("api/gm/", include("world.gm.urls")),
    path("api/narrative/", include("world.narrative.urls")),
    path("api/ships/", include("world.ships.urls")),
    path("api/travel/", include("world.travel.urls")),
    path("api/companions/", include("world.companions.urls")),
    path("api/assets/", include("world.assets.urls")),
    path("api/registration/", include("world.registration.urls")),
    path("api/staff/", include("world.registration.staff_urls")),
    path("api/downtime/", include("world.downtime.urls")),
    path("api/boards/", include("world.boards.urls", namespace="boards")),
    path("api/missives/", include("world.messengers.urls", namespace="messengers")),
    path("api/channels/", include("world.channels.urls", namespace="channels")),
    path("", include("world.scenes.urls")),
    path("", include("world.stories.urls")),
    path("webclient/", include("web.webclient.urls")),
    path("admin/", include("web.admin.urls")),
    path("accounts/", include("allauth.urls")),
    # The built-in face placeholder (#4889) is a public file of the frontend build. The dev
    # server serves it at this root path; the Django-served build keeps its public files
    # under /static/dist/, so the root path is sent there instead of to the app shell.
    path(
        "placeholder-portrait.svg",
        RedirectView.as_view(url="/static/dist/placeholder-portrait.svg", permanent=True),
        name="placeholder-portrait",
    ),
    # React frontend catch-all - must be last
    re_path(
        r"^(?!(?:admin(?:/|$)|api(?:/|$)|accounts(?:/|$)|webclient(?:/|$))).*$",
        FrontendAppView.as_view(),
        name="frontend-home",
    ),
]

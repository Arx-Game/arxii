from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView
from rest_framework.permissions import AllowAny

from web.api.views.account_settings_views import AccountSecuritySettingsView
from web.api.views.arx1_archive_views import Arx1ArchiveAuthorizeAPIView
from web.api.views.general_views import (
    CurrentUserAPIView,
    EmailVerificationAPIView,
    LogoutAPIView,
    RegisterAvailabilityAPIView,
    ResendEmailVerificationAPIView,
    SocialProvidersAPIView,
)
from web.api.views.page_background_views import PageBackgroundListAPIView
from web.api.views.patch_notes_views import PatchNotesAPIView
from web.api.views.search_views import (
    MissionGiverTargetSearchAPIView,
    OnlineCharacterSearchAPIView,
    RoomCharacterSearchAPIView,
)

urlpatterns = [
    path("backgrounds/", PageBackgroundListAPIView.as_view(), name="api-backgrounds"),
    path("patch-notes/", PatchNotesAPIView.as_view(), name="api-patch-notes"),
    # Caddy forward_auth subrequest for the Arx I archive vhost (#3320).
    path(
        "arx1-archive/authorize/",
        Arx1ArchiveAuthorizeAPIView.as_view(),
        name="api-arx1-archive-authorize",
    ),
    path("user/", CurrentUserAPIView.as_view(), name="api-current-user"),
    # Account security switches (#3591): the opt-in telnet block that rides on 2FA.
    path(
        "account/security-settings/",
        AccountSecuritySettingsView.as_view(),
        name="api-account-security-settings",
    ),
    path(
        "register/availability/",
        RegisterAvailabilityAPIView.as_view(),
        name="api-register-availability",
    ),
    # Custom logout endpoint (allauth headless doesn't provide one)
    path("auth/browser/v1/auth/logout", LogoutAPIView.as_view(), name="api-logout"),
    # Custom email verification endpoint (allauth headless API is broken)
    path(
        "auth/browser/v1/auth/email/verify",
        EmailVerificationAPIView.as_view(),
        name="api-email-verify",
    ),
    # Resend email verification for logged-in users
    path(
        "auth/browser/v1/auth/email/request",
        ResendEmailVerificationAPIView.as_view(),
        name="api-resend-email-verification",
    ),
    path(
        "characters/online/",
        OnlineCharacterSearchAPIView.as_view(),
        name="api-online-characters",
    ),
    path(
        "characters/room/",
        RoomCharacterSearchAPIView.as_view(),
        name="api-room-characters",
    ),
    path(
        "mission-giver-targets/",
        MissionGiverTargetSearchAPIView.as_view(),
        name="api-mission-giver-targets",
    ),
    # Social auth providers list
    path(
        "social-providers/",
        SocialProvidersAPIView.as_view(),
        name="api-social-providers",
    ),
    # OpenAPI schema for type generation
    path("schema/", SpectacularAPIView.as_view(permission_classes=[AllowAny]), name="schema"),
    # Django-allauth headless API endpoints
    path("auth/", include("allauth.headless.urls")),
    # Forms API
    path("forms/", include("world.forms.urls")),
    # Progression API
    path("progression/", include("world.progression.urls")),
    # Actions API
    path("actions/", include("actions.urls", namespace="actions")),
    # Mechanics API
    path("mechanics/", include("world.mechanics.urls", namespace="mechanics")),
    # Relationships API
    path("relationships/", include("world.relationships.urls", namespace="relationships")),
    # Checks API
    path("checks/", include("world.checks.urls", namespace="checks")),
    path("societies/", include("world.societies.urls", namespace="societies")),
    # Realm pages (#3725): the hub, a realm by slug, its organizations and boards
    path("realms/", include("world.realms.urls", namespace="realms")),
    # Building-manager API (#670)
    path("buildings/", include("world.buildings.urls", namespace="buildings")),
    # Worship + ceremonies (#2355/#2289)
    path("worship/", include("world.worship.urls", namespace="worship")),
    path("ceremonies/", include("world.ceremonies.urls", namespace="ceremonies")),
    # Pacts with beings (#4341): the pact card
    path("pacts/", include("world.pacts.urls", namespace="pacts")),
    # Wills & estate settlement (#1985)
    path("estates/", include("world.estates.urls", namespace="estates")),
]

"""General API views for the web interface."""

from allauth.account.models import EmailAddress
from django.contrib.auth import logout
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from evennia.accounts.models import AccountDB
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from web.api.payload_helpers import build_account_payload_context
from web.api.serializers import AccountPlayerSerializer
from web.api.throttles import AccountLookupThrottle


def _typed_text(typed: object) -> str | None:
    """``typed`` with the spaces around it cut, or None when no name or address can hold it.

    Blank text is kept as "", which each lookup answers as it answers a name or an address
    nobody holds. The database refuses to look up some characters, a NUL or a lone
    surrogate, with an error instead of "no such row". Sign-up refuses them in the same way.
    """
    try:
        return serializers.CharField(allow_blank=True).run_validation(typed)
    except serializers.ValidationError:
        return None


VERIFICATION_SENT = "Verification email sent"
#: What an address typed in before signing in is answered, whatever we hold for it (#5692).
VERIFICATION_SENT_IF_NEEDED = (
    "If an unverified account exists with this email, a verification email has been sent"
)


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CurrentUserAPIView(APIView):
    """Return the current authenticated user's data."""

    permission_classes = [AllowAny]

    def get(self, request, *args, **kwargs):
        """Return the current account."""
        data = None
        if request.user.is_authenticated:
            data = AccountPlayerSerializer(
                request.user,
                context=build_account_payload_context(request.user),
            ).data
        return Response(data)


class RegisterAvailabilityAPIView(APIView):
    """Check if a username is free for registration.

    Sign-up has to say when a username is taken, so this does too. It answers nothing about
    an email address (#5692): sign-up tells the owner of a used address by mail instead.
    """

    permission_classes = [AllowAny]
    throttle_classes = [AccountLookupThrottle]

    def get(self, request, *args, **kwargs):
        """Return whether the username is free."""
        # Availability check, not queryset filtering
        username = _typed_text(request.query_params.get("username"))  # noqa: USE_FILTERSET
        if username is None:
            return Response(
                {"detail": "username parameter required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        taken = AccountDB.objects.filter(username__iexact=username).exists()
        return Response({"username": not taken})


class LogoutAPIView(APIView):
    """Simple logout endpoint since allauth headless doesn't provide one."""

    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        """Log out the current user."""
        logout(request)
        return Response({"status": "success"})


class EmailVerificationAPIView(APIView):
    """Custom email verification endpoint to replace broken allauth headless API."""

    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        """Verify email using confirmation key."""
        from allauth.account import app_settings
        from allauth.account.models import get_emailconfirmation_model
        from django.core import signing

        key = request.data.get("key")
        if not key:
            return Response(
                {"detail": "Email confirmation key is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Get the appropriate confirmation model (HMAC or database-backed)
        confirmation_model = get_emailconfirmation_model()

        try:
            # For HMAC mode, we need to check if email is already verified
            # before calling from_key (which only returns unverified emails)
            if app_settings.EMAIL_CONFIRMATION_HMAC:
                # Extract the email address pk from the signed key
                max_age = 60 * 60 * 24 * app_settings.EMAIL_CONFIRMATION_EXPIRE_DAYS
                pk = signing.loads(key, max_age=max_age, salt=app_settings.SALT)
                # The address is verified, so opening the link again is a success (#5788).
                # Only a key this server signed gets here.
                try:
                    email_address = EmailAddress.objects.get(pk=pk)
                    if email_address.verified:
                        return Response({"detail": "Email address is already verified"})
                except EmailAddress.DoesNotExist:
                    pass  # Will be caught by from_key below

            # Use from_key to handle both HMAC and database confirmations
            confirmation = confirmation_model.from_key(key)

            if not confirmation:
                return Response(
                    {"detail": "Invalid email confirmation key"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Confirm the email address (handles verification and cleanup)
            email_address_confirmed = confirmation.confirm(request)

            if not email_address_confirmed:
                return Response(
                    {"detail": "Failed to verify email address"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            return Response({"detail": "Email successfully verified"})

        except (signing.SignatureExpired, signing.BadSignature):
            # Handle various errors (expired key, invalid signature, etc.)
            return Response(
                {"detail": "Invalid or expired email confirmation key"},
                status=status.HTTP_400_BAD_REQUEST,
            )


class SocialProvidersAPIView(APIView):
    """Return list of configured social auth providers."""

    permission_classes = [AllowAny]

    def get(self, request, *args, **kwargs):
        """Return available social auth providers with credentials configured."""
        from allauth.socialaccount.adapter import get_adapter

        adapter = get_adapter(request)
        provider_data = []

        # Get all configured providers from the adapter
        for provider in adapter.list_providers(request):
            # Only include providers that have credentials configured
            try:
                app = provider.app
                if app and app.client_id:
                    provider_data.append(
                        {
                            "id": provider.id,
                            "name": provider.name,
                        }
                    )
            except (AttributeError, KeyError):
                # Skip providers without proper configuration
                continue

        return Response({"providers": provider_data})


class ResendEmailVerificationAPIView(APIView):
    """Resend email verification for users (authenticated or with email parameter)."""

    permission_classes = [AllowAny]
    throttle_classes = [AccountLookupThrottle]

    def post(self, request, *args, **kwargs):
        """Resend verification email to current user or specified email."""
        if not request.user.is_authenticated:
            return self._resend_to_address(request)
        try:
            email_address = EmailAddress.objects.get(user=request.user, primary=True)
        except EmailAddress.DoesNotExist:
            return Response(
                {"detail": "No email address found"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Check if already verified
        if email_address.verified:
            return Response(
                {"detail": "Email already verified"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Send the confirmation email
        email_address.send_confirmation(request, signup=False)
        return Response({"detail": VERIFICATION_SENT})

    def _resend_to_address(self, request) -> Response:
        """Mail the address if it is waiting to be verified. Every address gets one answer."""
        typed = request.data.get("email")
        email = _typed_text(typed)
        if not typed or email is None:
            return Response(
                {"detail": "Email address is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        waiting = EmailAddress.objects.filter(email__iexact=email, verified=False).first()
        if waiting is not None:
            waiting.send_confirmation(request, signup=False)
        return Response({"detail": VERIFICATION_SENT_IF_NEEDED})

"""Custom django-allauth social account adapters for Arx II."""

from allauth.socialaccount.adapter import DefaultSocialAccountAdapter

from evennia_extensions.models import PlayerData
from world.registration.models import get_registration_config


class ArxSocialAccountAdapter(DefaultSocialAccountAdapter):
    """Custom social account adapter that creates PlayerData on social signup."""

    def is_open_for_signup(self, request, sociallogin):
        """While registration is closed, nobody signs up through another site (#6087).

        The parent asks the account adapter, which admits a request that carries a valid
        invite. An invite is used up only in ``ArxAccountAdapter.save_user``, which a social
        signup does not reach, so one invite would admit any number of people.
        """
        if not get_registration_config().registration_open:
            return False
        return super().is_open_for_signup(request, sociallogin)

    def save_user(self, request, sociallogin, form=None):
        """Save user from social login and create associated PlayerData."""
        user = super().save_user(request, sociallogin, form)

        # Create PlayerData for the new user (same as ArxAccountAdapter)
        PlayerData.objects.get_or_create(account=user)

        return user

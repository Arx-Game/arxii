"""Regression evidence for the account a signup makes (Sentry ARX2-8).

Who may sign up, and which address allauth's limits count, are asserted in
``test_signup_journey.py``, ``integration_tests/test_inviting_a_player_journeys.py`` and
``integration_tests/fuzz/test_account_gate_properties.py``.
"""

import json

from django.test import RequestFactory, TestCase

from evennia_extensions.adapters import ArxAccountAdapter


def _json_post_request(payload: dict) -> object:
    return RequestFactory().post(
        "/api/auth/browser/v1/auth/signup",
        data=json.dumps(payload),
        content_type="application/json",
    )


class NewUserTypeclassTests(TestCase):
    """Sentry ARX2-8: allauth's default ``new_user`` is ``get_user_model()()``.

    That is the base ``AccountDB``; Evennia pins ``db_typeclass_path`` to the
    class it was instantiated as, so every web-signup account stayed on ``AccountDB``
    forever and lacked the ``Account`` typeclass (no ``puppet``, no
    ``get_available_characters``, no ``cached_primary_persona_ids``).
    """

    def test_new_user_is_the_configured_account_typeclass(self):
        from django.conf import settings
        from evennia.utils.utils import class_from_module

        user = ArxAccountAdapter().new_user(_json_post_request({}))

        self.assertIsInstance(user, class_from_module(settings.BASE_ACCOUNT_TYPECLASS))
        self.assertEqual(user.db_typeclass_path, settings.BASE_ACCOUNT_TYPECLASS)

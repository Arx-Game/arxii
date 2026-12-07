"""Regression tests for connection acquisition during a PostgreSQL restart."""

from unittest import TestCase
from unittest.mock import Mock, call, patch

from django.db import OperationalError
from django.db.utils import ConnectionHandler
from django.test import tag
from psycopg import OperationalError as DriverError
from psycopg.errors import CannotConnectNow, InvalidPassword

from server.conf import settings as arx_settings


@tag("regression")
class PostgresStartupRetryTests(TestCase):
    """Regression for #5410."""

    def setUp(self):
        super().setUp()
        config = {
            "ENGINE": arx_settings.DATABASES["default"]["ENGINE"],
            "NAME": "arx",
        }
        self.database = ConnectionHandler({"default": config})["default"]
        self.driver_connection = Mock()
        self.starting_up = DriverError(
            "connection failed: FATAL:  the database system is starting up"
        )

    def test_connection_recovers_after_startup_refusal(self):
        with (
            patch.object(
                self.database.Database,
                "connect",
                side_effect=[self.starting_up, self.starting_up, self.driver_connection],
            ) as connect,
            patch("time.sleep") as sleep,
            patch.object(self.database, "init_connection_state"),
        ):
            self.database.ensure_connection()

        self.assertIs(self.database.connection, self.driver_connection)
        self.assertEqual(connect.call_count, 3)
        self.assertEqual(sleep.call_args_list, [call(0.25), call(0.5)])

    def test_persistent_startup_refusal_propagates(self):
        starting_up = CannotConnectNow("the database system is starting up")
        with (
            patch.object(self.database.Database, "connect", side_effect=starting_up) as connect,
            patch("time.sleep") as sleep,
            self.assertRaises(OperationalError) as raised,
        ):
            self.database.ensure_connection()

        self.assertIs(raised.exception.__cause__, starting_up)
        self.assertEqual(connect.call_count, 4)
        self.assertEqual(sleep.call_args_list, [call(0.25), call(0.5), call(1.0)])

    def test_unrelated_connection_failures_are_not_retried(self):
        for failure in (
            CannotConnectNow("the database system is shutting down"),
            InvalidPassword("the database system is starting up"),
            DriverError("connection failed: Connection refused"),
        ):
            with (
                self.subTest(failure=type(failure).__name__),
                patch.object(self.database.Database, "connect", side_effect=failure) as connect,
                patch("time.sleep") as sleep,
                self.assertRaises(OperationalError),
            ):
                self.database.ensure_connection()

            connect.assert_called_once()
            sleep.assert_not_called()

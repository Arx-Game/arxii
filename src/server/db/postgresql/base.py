"""Django PostgreSQL backend that tolerates brief startup refusals."""

import re
import time

from django.db.backends.postgresql.base import DatabaseWrapper as DjangoDatabaseWrapper
from psycopg import OperationalError
from psycopg.errors import CannotConnectNow

_RETRY_DELAYS = (0.25, 0.5, 1.0)
_STARTUP_REFUSAL = re.compile(r"\bFATAL:\s+the database system is starting up[ \t]*$", re.MULTILINE)


def _is_startup_refusal(error: OperationalError) -> bool:
    """Distinguish startup from other connection failures, including shutdown."""
    if error.sqlstate not in (None, CannotConnectNow.sqlstate):
        return False
    # libpq may supply only a formatted diagnostic when the connection fails.
    return (
        str(error).strip() == "the database system is starting up"
        or _STARTUP_REFUSAL.search(str(error)) is not None
    )


class DatabaseWrapper(DjangoDatabaseWrapper):
    """Retry connection acquisition before Django can execute a statement."""

    def get_new_connection(self, conn_params):
        """Open a connection, allowing up to three retries during startup."""
        for delay in _RETRY_DELAYS:
            try:
                return super().get_new_connection(conn_params)
            except OperationalError as error:
                if not _is_startup_refusal(error):
                    raise
                time.sleep(delay)
        return super().get_new_connection(conn_params)

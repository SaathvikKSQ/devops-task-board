"""Task storage in PostgreSQL."""

import logging
import os
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolClosed, PoolTimeout, TooManyRequests

logger = logging.getLogger("devops-task-board")

SCHEMA = Path(__file__).resolve().parent / "schema.sql"
SCHEMA_LOCK = 7_203_301  # any fixed number, shared by all replicas
MAX_ID = 2**63 - 1  # largest PostgreSQL bigint


class DatabaseUnavailable(Exception):
    """The database cannot be reached or did not answer in time."""


def settings_from_env():
    names = ("DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD")
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        raise ValueError(f"Missing environment variables: {', '.join(missing)}")
    return {
        "host": os.environ["DB_HOST"],
        "port": os.environ.get("DB_PORT", "5432"),
        "dbname": os.environ["DB_NAME"],
        "user": os.environ["DB_USER"],
        "password": os.environ["DB_PASSWORD"],
    }


class TaskStore:
    """Reads and writes tasks through a small connection pool.

    The pool opens in the background, so the app starts even when the database
    is down and recovers by itself when the database returns.
    """

    def __init__(self, settings, max_size=5):
        self._schema_ready = False
        self._pool = ConnectionPool(
            kwargs={
                **settings,
                "row_factory": dict_row,
                "connect_timeout": 3,
                # Give up on slow queries and dead connections.
                "options": "-c statement_timeout=5000",
                "tcp_user_timeout": 5000,
            },
            min_size=1,
            max_size=max_size,
            timeout=3,
            # Stop retrying soon: the next request starts a fresh attempt. The
            # default waits longer and longer, which would delay recovery.
            reconnect_timeout=5,
            # Replace connections that broke while they were idle.
            check=ConnectionPool.check_connection,
            open=False,
        )
        self._pool.open(wait=False)

    def close(self):
        self._pool.close()

    @contextmanager
    def _connection(self, timeout=None):
        try:
            # Commits on success and rolls back on error.
            with self._pool.connection(timeout=timeout) as conn:
                if not self._schema_ready:
                    self._create_schema(conn)
                yield conn
        except (
            PoolTimeout,
            PoolClosed,
            TooManyRequests,
            psycopg.OperationalError,
            psycopg.InterfaceError,
        ) as error:
            raise DatabaseUnavailable(str(error)) from error

    def _create_schema(self, conn):
        with conn.transaction():
            # Only one replica creates the table. The others wait, then see it.
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK,))
            row = conn.execute("SELECT to_regclass('tasks') AS name").fetchone()
            if row["name"] is None:
                conn.execute(SCHEMA.read_bytes())
                logger.info(
                    "Created database schema",
                    extra={"fields": {"event": "schema_created"}},
                )
        self._schema_ready = True

    def check(self):
        """Raise an error unless task requests can be served."""
        with self._connection(timeout=2) as conn:
            conn.execute("SELECT id FROM tasks LIMIT 1")

    def list(self):
        with self._connection() as conn:
            return conn.execute(
                "SELECT id, title, done FROM tasks ORDER BY id"
            ).fetchall()

    def create(self, title):
        with self._connection() as conn:
            return conn.execute(
                "INSERT INTO tasks (title) VALUES (%s) RETURNING id, title, done",
                (title,),
            ).fetchone()

    def set_done(self, task_id, done):
        """Return the updated task, or None if it does not exist."""
        if not 0 < task_id <= MAX_ID:
            return None
        with self._connection() as conn:
            return conn.execute(
                "UPDATE tasks SET done = %s WHERE id = %s RETURNING id, title, done",
                (done, task_id),
            ).fetchone()

    def delete(self, task_id):
        """Return True if the task existed."""
        if not 0 < task_id <= MAX_ID:
            return False
        with self._connection() as conn:
            return (
                conn.execute("DELETE FROM tasks WHERE id = %s", (task_id,)).rowcount
                == 1
            )

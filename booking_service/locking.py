import hashlib
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import text

from database.connection import engine


# Generate a stable PostgreSQL advisory lock key
def get_lock_key(booking_id: UUID) -> int:

    digest = hashlib.sha256(
        f"booking:{booking_id}".encode("utf-8")
    ).digest()

    return int.from_bytes(
        digest[:8],
        byteorder="big",
        signed=True,
    )


# Acquire a distributed lock for a booking
@contextmanager
def booking_lock(booking_id: UUID):

    lock_key = get_lock_key(booking_id)

    with engine.begin() as connection:

        acquired = connection.execute(
            text("""
                SELECT pg_try_advisory_xact_lock(
                    CAST(:lock_key AS BIGINT)
                )
            """),
            {"lock_key": lock_key},
        ).scalar_one()

        yield bool(acquired)
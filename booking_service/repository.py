from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from booking_service.schemas import (
    BookingCreate,
    BookingConfirmedEvent,
)


class BookingNotFoundError(Exception):
    pass


class BookingConflictError(Exception):
    pass


# Create a pending booking or retrieve an existing one
def create_or_get_booking(
    db: Session,
    booking: BookingCreate,
    idempotency_key: str,
):
    with db.begin():
        parameters = {
            "id": uuid4(),
            "event_id": booking.event_id,
            "user_id": booking.user_id,
            "idempotency_key": idempotency_key,
        }

        result = db.execute(
            text("""
                INSERT INTO bookings (
                    id,
                    event_id,
                    user_id,
                    status,
                    idempotency_key
                )
                VALUES (
                    :id,
                    :event_id,
                    :user_id,
                    'pending',
                    :idempotency_key
                )
                ON CONFLICT (idempotency_key) DO NOTHING
                RETURNING *
            """),
            parameters,
        ).mappings().first()

        if result is not None:
            return dict(result), True

        existing = db.execute(
            text("""
                SELECT *
                FROM bookings
                WHERE idempotency_key = :idempotency_key
            """),
            {"idempotency_key": idempotency_key},
        ).mappings().one()

        if (
            existing["event_id"] != booking.event_id
            or existing["user_id"] != booking.user_id
        ):
            raise BookingConflictError(
                "Idempotency key already used "
                "with a different request"
            )

        return dict(existing), False


# Get all bookings
def get_all_bookings(db: Session):
    with db.begin():
        result = db.execute(
            text("""
                SELECT *
                FROM bookings
                ORDER BY created_at DESC
            """)
        ).mappings().all()

        return [dict(row) for row in result]


# Get a booking by ID
def get_booking(db: Session, booking_id):
    with db.begin():
        result = db.execute(
            text("""
                SELECT *
                FROM bookings
                WHERE id = :booking_id
            """),
            {"booking_id": booking_id},
        ).mappings().first()

        if result is None:
            raise BookingNotFoundError(
                "Booking not found"
            )

        return dict(result)


# Confirm a booking and create its outbox event
def confirm_booking(db: Session, booking_id):
    with db.begin():
        booking = db.execute(
            text("""
                SELECT *
                FROM bookings
                WHERE id = :booking_id
                FOR UPDATE
            """),
            {"booking_id": booking_id},
        ).mappings().first()

        if booking is None:
            raise BookingNotFoundError(
                "Booking not found"
            )

        if booking["status"] == "confirmed":
            return dict(booking)

        if booking["status"] != "pending":
            raise BookingConflictError(
                "Booking cannot be confirmed"
            )

        result = db.execute(
            text("""
                UPDATE bookings
                SET status = 'confirmed',
                    updated_at = NOW()
                WHERE id = :booking_id
                RETURNING *
            """),
            {"booking_id": booking_id},
        ).mappings().one()

        event = BookingConfirmedEvent(
            event_message_id=uuid4(),
            booking_id=booking_id,
            event_id=result["event_id"],
            user_id=result["user_id"],
            created_at=result["updated_at"],
        )

        db.execute(
            text("""
                INSERT INTO outbox_events (
                    event_message_id,
                    booking_id,
                    event_type,
                    payload
                )
                VALUES (
                    :event_message_id,
                    :booking_id,
                    :event_type,
                    CAST(:payload AS JSONB)
                )
            """),
            {
                "event_message_id": event.event_message_id,
                "booking_id": booking_id,
                "event_type": event.event_type,
                "payload": event.model_dump_json(),
            },
        )

        return dict(result)


# Mark a definitively rejected booking as failed
def fail_booking(
    db: Session,
    booking_id,
    failure_code: int,
    failure_detail: str,
):
    with db.begin():
        result = db.execute(
            text("""
                UPDATE bookings
                SET status = 'failed',
                    failure_code = :failure_code,
                    failure_detail = :failure_detail,
                    updated_at = NOW()
                WHERE id = :booking_id
                  AND status = 'pending'
                RETURNING *
            """),
            {
                "booking_id": booking_id,
                "failure_code": failure_code,
                "failure_detail": failure_detail,
            },
        ).mappings().first()

        return dict(result) if result else None


# Start booking cancellation
def start_cancellation(db: Session, booking_id):
    with db.begin():
        booking = db.execute(
            text("""
                SELECT *
                FROM bookings
                WHERE id = :booking_id
                FOR UPDATE
            """),
            {"booking_id": booking_id},
        ).mappings().first()

        if booking is None:
            raise BookingNotFoundError(
                "Booking not found"
            )

        if booking["status"] in (
            "cancelled",
            "cancelling",
        ):
            return dict(booking)

        if booking["status"] != "confirmed":
            raise BookingConflictError(
                "Only confirmed bookings can be cancelled"
            )

        result = db.execute(
            text("""
                UPDATE bookings
                SET status = 'cancelling',
                    updated_at = NOW()
                WHERE id = :booking_id
                RETURNING *
            """),
            {"booking_id": booking_id},
        ).mappings().one()

        return dict(result)


# Complete booking cancellation
def complete_cancellation(db: Session, booking_id):
    with db.begin():
        result = db.execute(
            text("""
                UPDATE bookings
                SET status = 'cancelled',
                    updated_at = NOW()
                WHERE id = :booking_id
                  AND status = 'cancelling'
                RETURNING *
            """),
            {"booking_id": booking_id},
        ).mappings().first()

        if result is not None:
            return dict(result)

        existing = db.execute(
            text("""
                SELECT *
                FROM bookings
                WHERE id = :booking_id
            """),
            {"booking_id": booking_id},
        ).mappings().first()

        if existing is None:
            raise BookingNotFoundError(
                "Booking not found"
            )

        if existing["status"] == "cancelled":
            return dict(existing)

        raise BookingConflictError(
            "Booking cancellation cannot be completed"
        )


# Retrieve incomplete booking operations
def get_incomplete_bookings(db: Session):
    with db.begin():
        result = db.execute(
            text("""
                SELECT *
                FROM bookings
                WHERE status IN (
                    'pending',
                    'cancelling'
                )
                ORDER BY updated_at
            """)
        ).mappings().all()

        return [dict(row) for row in result]
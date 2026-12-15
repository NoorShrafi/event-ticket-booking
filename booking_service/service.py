from uuid import UUID

from sqlalchemy.orm import Session

from booking_service import repository
from booking_service import events_client
from booking_service.locking import booking_lock
from booking_service.schemas import BookingCreate


class BookingServiceError(Exception):

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


# Process a pending booking with distributed locking
def process_pending_booking(db: Session, booking: dict):

    booking_id = booking["id"]

    with booking_lock(booking_id) as acquired:

        if not acquired:
            raise BookingServiceError(
                503,
                "Booking is currently being processed",
            )

        # Read the latest state after acquiring the lock
        current = repository.get_booking(
            db,
            booking_id,
        )

        if current["status"] in (
            "confirmed",
            "cancelling",
            "cancelled",
        ):
            return current

        if current["status"] == "failed":
            raise BookingServiceError(
                current["failure_code"] or 409,
                current["failure_detail"] or "Booking failed",
            )

        if current["status"] != "pending":
            raise BookingServiceError(
                409,
                "Invalid booking state",
            )

        return _reserve_and_confirm(db, current)


# Internal reservation operation
def _reserve_and_confirm(db: Session, booking: dict):

    booking_id = booking["id"]
    event_id = booking["event_id"]

    try:

        result = events_client.reserve_seat(
            event_id,
            booking_id,
        )

    except events_client.EventsServiceError as exc:

        # Definitive rejection
        if exc.status_code in (400, 404, 409, 422):

            repository.fail_booking(
                db,
                booking_id,
                exc.status_code,
                exc.detail,
            )

            current = repository.get_booking(
                db,
                booking_id,
            )

            if current["status"] == "failed":
                raise BookingServiceError(
                    current["failure_code"],
                    current["failure_detail"],
                ) from exc

            return current

        # Preserve uncertain bookings for recovery
        raise BookingServiceError(
            exc.status_code,
            "Booking is pending reconciliation",
        ) from exc

    # Validate the reservation response
    if (
        result.get("status") != "reserved"
        or result.get("event_id") != event_id
        or str(result.get("booking_id")) != str(booking_id)
    ):
        raise BookingServiceError(
            502,
            "Invalid reservation response",
        )

    # Confirm booking and create outbox event
    return repository.confirm_booking(
        db,
        booking_id,
    )


# Create a booking safely
def create_booking(
    db: Session,
    request: BookingCreate,
    idempotency_key: str,
):

    idempotency_key = idempotency_key.strip()

    if not idempotency_key or len(idempotency_key) > 255:
        raise BookingServiceError(
            400,
            "Invalid Idempotency-Key",
        )

    booking, created = repository.create_or_get_booking(
        db,
        request,
        idempotency_key,
    )

    if booking["status"] in (
        "confirmed",
        "cancelling",
        "cancelled",
    ):
        return booking

    if booking["status"] == "failed":
        raise BookingServiceError(
            booking["failure_code"] or 409,
            booking["failure_detail"] or "Booking failed",
        )

    return process_pending_booking(db, booking)


# Internal seat release operation
def _release_and_cancel(db: Session, booking: dict):

    booking_id = booking["id"]
    event_id = booking["event_id"]

    try:

        result = events_client.release_seat(
            event_id,
            booking_id,
        )

    except events_client.EventsServiceError as exc:

        raise BookingServiceError(
            exc.status_code,
            "Cancellation requires reconciliation",
        ) from exc

    # Validate the release response
    if (
        result.get("status") != "released"
        or result.get("event_id") != event_id
        or str(result.get("booking_id")) != str(booking_id)
    ):
        raise BookingServiceError(
            502,
            "Invalid release response",
        )

    return repository.complete_cancellation(
        db,
        booking_id,
    )


# Recover a pending cancellation with distributed locking
def process_cancellation(db: Session, booking: dict):

    booking_id = booking["id"]

    with booking_lock(booking_id) as acquired:

        if not acquired:
            raise BookingServiceError(
                503,
                "Booking is currently being processed",
            )

        current = repository.get_booking(
            db,
            booking_id,
        )

        if current["status"] == "cancelled":
            return current

        if current["status"] != "cancelling":
            raise BookingServiceError(
                409,
                "Invalid cancellation state",
            )

        return _release_and_cancel(db, current)


# Cancel a booking safely
def cancel_booking(db: Session, booking_id: UUID):

    with booking_lock(booking_id) as acquired:

        if not acquired:
            raise BookingServiceError(
                503,
                "Booking is currently being processed",
            )

        booking = repository.start_cancellation(
            db,
            booking_id,
        )

        if booking["status"] == "cancelled":
            return booking

        return _release_and_cancel(db, booking)
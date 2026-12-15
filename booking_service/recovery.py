import logging

from database.connection import SessionLocal
from booking_service import repository
from booking_service import service


logger = logging.getLogger(__name__)


# Recover incomplete booking operations
def recover_pending_operations(batch_size: int = 20):

    recovered_count = 0

    # Retrieve incomplete bookings
    with SessionLocal() as db:
        bookings = repository.get_incomplete_bookings(db)

    for booking in bookings[:batch_size]:

        booking_id = booking["id"]

        try:
            with SessionLocal() as db:

                # Read the latest booking state
                current = repository.get_booking(
                    db,
                    booking_id,
                )

                # Recover a pending reservation
                if current["status"] == "pending":

                    result = service.process_pending_booking(
                        db,
                        current,
                    )

                # Recover a pending cancellation
                elif current["status"] == "cancelling":

                    result = service.process_cancellation(
                        db,
                        current,
                    )

                else:
                    continue

                if result["status"] in (
                    "confirmed",
                    "cancelled",
                ):
                    recovered_count += 1

                    logger.info(
                        "Recovered booking %s: %s",
                        booking_id,
                        result["status"],
                    )

        except service.BookingServiceError as exc:

            logger.warning(
                "Recovery attempt for booking %s: %s",
                booking_id,
                exc.detail,
            )

        except Exception:

            logger.exception(
                "Recovery failed for booking %s",
                booking_id,
            )

    return recovered_count
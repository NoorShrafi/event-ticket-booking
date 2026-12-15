from contextlib import contextmanager
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest

from booking_service import service
from booking_service import repository
from booking_service import events_client
from booking_service.schemas import BookingCreate


BOOKING_ID = UUID(
    "550e8400-e29b-41d4-a716-446655440000"
)

IDEMPOTENCY_KEY = "booking-request-001"

BOOKING_REQUEST = BookingCreate(
    event_id=1,
    user_id=101,
)

PENDING_BOOKING = {
    "id": BOOKING_ID,
    "event_id": 1,
    "user_id": 101,
    "status": "pending",
    "idempotency_key": IDEMPOTENCY_KEY,
    "failure_code": None,
    "failure_detail": None,
}

CONFIRMED_BOOKING = {
    **PENDING_BOOKING,
    "status": "confirmed",
}

CANCELLING_BOOKING = {
    **PENDING_BOOKING,
    "status": "cancelling",
}

CANCELLED_BOOKING = {
    **PENDING_BOOKING,
    "status": "cancelled",
}

FAILED_BOOKING = {
    **PENDING_BOOKING,
    "status": "failed",
    "failure_code": 409,
    "failure_detail": "No available seats",
}

RESERVATION_RESPONSE = {
    "event_id": 1,
    "booking_id": str(BOOKING_ID),
    "status": "reserved",
    "available_seats": 9,
}

RELEASE_RESPONSE = {
    "event_id": 1,
    "booking_id": str(BOOKING_ID),
    "status": "released",
    "available_seats": 10,
}


@pytest.fixture
def db():
    return MagicMock()


# Simulate a successfully acquired distributed lock
@contextmanager
def acquired_lock(booking_id):
    yield True


# Simulate a lock held by another service replica
@contextmanager
def unavailable_lock(booking_id):
    yield False


@pytest.fixture(autouse=True)
def mock_booking_lock():

    with patch.object(
        service,
        "booking_lock",
        side_effect=acquired_lock,
    ) as mock_lock:

        yield mock_lock


# Test 1: Successful booking
def test_successful_booking(db):

    with patch.object(
        repository,
        "create_or_get_booking",
        return_value=(PENDING_BOOKING, True),
    ), patch.object(
        repository,
        "get_booking",
        return_value=PENDING_BOOKING,
    ), patch.object(
        events_client,
        "reserve_seat",
        return_value=RESERVATION_RESPONSE,
    ), patch.object(
        repository,
        "confirm_booking",
        return_value=CONFIRMED_BOOKING,
    ):

        result = service.create_booking(
            db,
            BOOKING_REQUEST,
            IDEMPOTENCY_KEY,
        )

        assert result["status"] == "confirmed"


# Test 2: Duplicate booking
def test_duplicate_booking(db):

    with patch.object(
        repository,
        "create_or_get_booking",
        return_value=(CONFIRMED_BOOKING, False),
    ), patch.object(
        events_client,
        "reserve_seat",
    ) as mock_reserve:

        result = service.create_booking(
            db,
            BOOKING_REQUEST,
            IDEMPOTENCY_KEY,
        )

        assert result == CONFIRMED_BOOKING
        mock_reserve.assert_not_called()


# Test 3: Idempotency conflict
def test_idempotency_conflict(db):

    with patch.object(
        repository,
        "create_or_get_booking",
        side_effect=repository.BookingConflictError(
            "Idempotency conflict"
        ),
    ):

        with pytest.raises(
            repository.BookingConflictError
        ):

            service.create_booking(
                db,
                BOOKING_REQUEST,
                IDEMPOTENCY_KEY,
            )


# Test 4: Invalid idempotency key
def test_invalid_idempotency_key(db):

    with pytest.raises(
        service.BookingServiceError
    ) as exc:

        service.create_booking(
            db,
            BOOKING_REQUEST,
            " ",
        )

    assert exc.value.status_code == 400


# Test 5: No available seats
def test_no_available_seats(db):

    with patch.object(
        repository,
        "create_or_get_booking",
        return_value=(PENDING_BOOKING, True),
    ), patch.object(
        repository,
        "get_booking",
        side_effect=[
            PENDING_BOOKING,
            FAILED_BOOKING,
        ],
    ), patch.object(
        events_client,
        "reserve_seat",
        side_effect=events_client.EventsServiceError(
            409,
            "No available seats",
        ),
    ), patch.object(
        repository,
        "fail_booking",
    ) as mock_fail:

        with pytest.raises(
            service.BookingServiceError
        ) as exc:

            service.create_booking(
                db,
                BOOKING_REQUEST,
                IDEMPOTENCY_KEY,
            )

        assert exc.value.status_code == 409
        mock_fail.assert_called_once()


# Test 6: Booking timeout
def test_booking_timeout(db):

    with patch.object(
        repository,
        "create_or_get_booking",
        return_value=(PENDING_BOOKING, True),
    ), patch.object(
        repository,
        "get_booking",
        return_value=PENDING_BOOKING,
    ), patch.object(
        events_client,
        "reserve_seat",
        side_effect=events_client.EventsServiceError(
            504,
            "Request timeout",
        ),
    ), patch.object(
        repository,
        "fail_booking",
    ) as mock_fail:

        with pytest.raises(
            service.BookingServiceError
        ) as exc:

            service.create_booking(
                db,
                BOOKING_REQUEST,
                IDEMPOTENCY_KEY,
            )

        assert exc.value.status_code == 504
        mock_fail.assert_not_called()


# Test 7: Recover pending booking
def test_pending_booking_recovery(db):

    with patch.object(
        repository,
        "get_booking",
        return_value=PENDING_BOOKING,
    ), patch.object(
        events_client,
        "reserve_seat",
        return_value=RESERVATION_RESPONSE,
    ), patch.object(
        repository,
        "confirm_booking",
        return_value=CONFIRMED_BOOKING,
    ):

        result = service.process_pending_booking(
            db,
            PENDING_BOOKING,
        )

        assert result["status"] == "confirmed"


# Test 8: Successful cancellation
def test_successful_cancellation(db):

    with patch.object(
        repository,
        "start_cancellation",
        return_value=CANCELLING_BOOKING,
    ), patch.object(
        events_client,
        "release_seat",
        return_value=RELEASE_RESPONSE,
    ), patch.object(
        repository,
        "complete_cancellation",
        return_value=CANCELLED_BOOKING,
    ):

        result = service.cancel_booking(
            db,
            BOOKING_ID,
        )

        assert result["status"] == "cancelled"


# Test 9: Duplicate cancellation
def test_duplicate_cancellation(db):

    with patch.object(
        repository,
        "start_cancellation",
        return_value=CANCELLED_BOOKING,
    ), patch.object(
        events_client,
        "release_seat",
    ) as mock_release:

        result = service.cancel_booking(
            db,
            BOOKING_ID,
        )

        assert result == CANCELLED_BOOKING
        mock_release.assert_not_called()


# Test 10: Cancellation timeout
def test_cancellation_timeout(db):

    with patch.object(
        repository,
        "start_cancellation",
        return_value=CANCELLING_BOOKING,
    ), patch.object(
        events_client,
        "release_seat",
        side_effect=events_client.EventsServiceError(
            504,
            "Request timeout",
        ),
    ), patch.object(
        repository,
        "complete_cancellation",
    ) as mock_complete:

        with pytest.raises(
            service.BookingServiceError
        ) as exc:

            service.cancel_booking(
                db,
                BOOKING_ID,
            )

        assert exc.value.status_code == 504
        mock_complete.assert_not_called()


# Test 11: Booking lock unavailable
def test_booking_lock_unavailable(db):

    with patch.object(
        service,
        "booking_lock",
        side_effect=unavailable_lock,
    ), patch.object(
        repository,
        "get_booking",
    ) as mock_get, patch.object(
        events_client,
        "reserve_seat",
    ) as mock_reserve:

        with pytest.raises(
            service.BookingServiceError
        ) as exc:

            service.process_pending_booking(
                db,
                PENDING_BOOKING,
            )

        assert exc.value.status_code == 503

        mock_get.assert_not_called()
        mock_reserve.assert_not_called()


# Test 12: Cancellation lock unavailable
def test_cancellation_lock_unavailable(db):

    with patch.object(
        service,
        "booking_lock",
        side_effect=unavailable_lock,
    ), patch.object(
        repository,
        "start_cancellation",
    ) as mock_start, patch.object(
        events_client,
        "release_seat",
    ) as mock_release:

        with pytest.raises(
            service.BookingServiceError
        ) as exc:

            service.cancel_booking(
                db,
                BOOKING_ID,
            )

        assert exc.value.status_code == 503

        mock_start.assert_not_called()
        mock_release.assert_not_called()


# Test 13: Booking confirmed by another replica
def test_booking_already_confirmed(db):

    with patch.object(
        repository,
        "get_booking",
        return_value=CONFIRMED_BOOKING,
    ), patch.object(
        events_client,
        "reserve_seat",
    ) as mock_reserve:

        result = service.process_pending_booking(
            db,
            PENDING_BOOKING,
        )

        assert result == CONFIRMED_BOOKING
        mock_reserve.assert_not_called()


# Test 14: Booking failed by another replica
def test_booking_already_failed(db):

    with patch.object(
        repository,
        "get_booking",
        return_value=FAILED_BOOKING,
    ), patch.object(
        events_client,
        "reserve_seat",
    ) as mock_reserve:

        with pytest.raises(
            service.BookingServiceError
        ) as exc:

            service.process_pending_booking(
                db,
                PENDING_BOOKING,
            )

        assert exc.value.status_code == 409
        mock_reserve.assert_not_called()


# Test 15: Cancellation completed by another replica
def test_cancellation_already_completed(db):

    with patch.object(
        repository,
        "get_booking",
        return_value=CANCELLED_BOOKING,
    ), patch.object(
        events_client,
        "release_seat",
    ) as mock_release:

        result = service.process_cancellation(
            db,
            CANCELLING_BOOKING,
        )

        assert result == CANCELLED_BOOKING
        mock_release.assert_not_called()


# Test 16: Recovery cancellation lock unavailable
def test_recovery_cancellation_lock_unavailable(db):

    with patch.object(
        service,
        "booking_lock",
        side_effect=unavailable_lock,
    ), patch.object(
        events_client,
        "release_seat",
    ) as mock_release:

        with pytest.raises(
            service.BookingServiceError
        ) as exc:

            service.process_cancellation(
                db,
                CANCELLING_BOOKING,
            )

        assert exc.value.status_code == 503
        mock_release.assert_not_called()
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from database.connection import get_db
from booking_service.main import app
from booking_service import main
from booking_service import repository
from booking_service import service


BOOKING_ID = "550e8400-e29b-41d4-a716-446655440000"

BOOKING_DATA = {
    "event_id": 1,
    "user_id": 101,
}

HEADERS = {
    "Idempotency-Key": "booking-request-001"
}

BOOKING_RESPONSE = {
    "id": BOOKING_ID,
    "event_id": 1,
    "user_id": 101,
    "status": "confirmed",
    "created_at": "2026-12-15T18:00:00Z",
    "updated_at": "2026-12-15T18:00:01Z",
}


@pytest.fixture
def client():

    app.dependency_overrides[get_db] = lambda: MagicMock()

    try:
        with patch.object(
            main,
            "BACKGROUND_TASKS_ENABLED",
            False,
        ):
            with TestClient(app) as test_client:
                yield test_client
    finally:
        app.dependency_overrides.clear()


# Test 1: Health check
def test_health(client):

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["service"] == "booking-service"


# Test 2: Create booking
def test_create_booking(client):

    with patch.object(
        service,
        "create_booking",
        return_value=BOOKING_RESPONSE,
    ) as mock_create:

        response = client.post(
            "/bookings",
            json=BOOKING_DATA,
            headers=HEADERS,
        )

        assert response.status_code == 201
        assert response.json()["status"] == "confirmed"
        assert response.json()["id"] == BOOKING_ID

        assert (
            mock_create.call_args.args[2]
            == HEADERS["Idempotency-Key"]
        )


# Test 3: Missing idempotency key
def test_missing_idempotency_key(client):

    response = client.post(
        "/bookings",
        json=BOOKING_DATA,
    )

    assert response.status_code == 422


# Test 4: Invalid booking data
def test_invalid_booking_data(client):

    response = client.post(
        "/bookings",
        json={
            "event_id": -1,
            "user_id": 101,
        },
        headers=HEADERS,
    )

    assert response.status_code == 422


# Test 5: Idempotency conflict
def test_idempotency_conflict(client):

    with patch.object(
        service,
        "create_booking",
        side_effect=repository.BookingConflictError(
            "Idempotency key already used"
        ),
    ):

        response = client.post(
            "/bookings",
            json=BOOKING_DATA,
            headers=HEADERS,
        )

        assert response.status_code == 409


# Test 6: No available seats
def test_no_available_seats(client):

    with patch.object(
        service,
        "create_booking",
        side_effect=service.BookingServiceError(
            409,
            "No available seats",
        ),
    ):

        response = client.post(
            "/bookings",
            json=BOOKING_DATA,
            headers=HEADERS,
        )

        assert response.status_code == 409


# Test 7: Events Service unavailable
def test_service_unavailable(client):

    with patch.object(
        service,
        "create_booking",
        side_effect=service.BookingServiceError(
            503,
            "Booking is pending reconciliation",
        ),
    ):

        response = client.post(
            "/bookings",
            json=BOOKING_DATA,
            headers=HEADERS,
        )

        assert response.status_code == 503


# Test 8: Booking timeout
def test_booking_timeout(client):

    with patch.object(
        service,
        "create_booking",
        side_effect=service.BookingServiceError(
            504,
            "Booking is pending reconciliation",
        ),
    ):

        response = client.post(
            "/bookings",
            json=BOOKING_DATA,
            headers=HEADERS,
        )

        assert response.status_code == 504


# Test 9: List bookings
def test_get_all_bookings(client):

    with patch.object(
        repository,
        "get_all_bookings",
        return_value=[BOOKING_RESPONSE],
    ):

        response = client.get("/bookings")

        assert response.status_code == 200
        assert len(response.json()) == 1


# Test 10: Get booking details
def test_get_booking(client):

    with patch.object(
        repository,
        "get_booking",
        return_value=BOOKING_RESPONSE,
    ):

        response = client.get(
            f"/bookings/{BOOKING_ID}"
        )

        assert response.status_code == 200
        assert response.json()["id"] == BOOKING_ID


# Test 11: Booking not found
def test_booking_not_found(client):

    with patch.object(
        repository,
        "get_booking",
        side_effect=repository.BookingNotFoundError(
            "Booking not found"
        ),
    ):

        response = client.get(
            f"/bookings/{BOOKING_ID}"
        )

        assert response.status_code == 404


# Test 12: Cancel booking
def test_cancel_booking(client):

    with patch.object(
        service,
        "cancel_booking",
        return_value={
            **BOOKING_RESPONSE,
            "status": "cancelled",
        },
    ) as mock_cancel:

        response = client.delete(
            f"/bookings/{BOOKING_ID}"
        )

        assert response.status_code == 204
        assert response.content == b""

        assert (
            mock_cancel.call_args.args[1]
            == UUID(BOOKING_ID)
        )


# Test 13: Cancellation conflict
def test_cancellation_conflict(client):

    with patch.object(
        service,
        "cancel_booking",
        side_effect=repository.BookingConflictError(
            "Only confirmed bookings can be cancelled"
        ),
    ):

        response = client.delete(
            f"/bookings/{BOOKING_ID}"
        )

        assert response.status_code == 409


# Test 14: Invalid booking UUID
def test_invalid_booking_id(client):

    response = client.get(
        "/bookings/invalid-id"
    )

    assert response.status_code == 422


# Test 15: Cancellation timeout
def test_cancellation_timeout(client):

    with patch.object(
        service,
        "cancel_booking",
        side_effect=service.BookingServiceError(
            504,
            "Cancellation requires reconciliation",
        ),
    ):

        response = client.delete(
            f"/bookings/{BOOKING_ID}"
        )

        assert response.status_code == 504
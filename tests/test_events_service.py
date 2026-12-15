from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from database.connection import get_db
from events_service.main import app
from events_service.repository import (
    EventNotFoundError,
    EventConflictError,
)


BOOKING_ID = "550e8400-e29b-41d4-a716-446655440000"

EVENT_DATA = {
    "name": "Technology Conference",
    "location": "Conference Hall",
    "date": "2027-01-20T10:00:00Z",
    "capacity": 50,
}

EVENT_RESPONSE = {
    "id": 1,
    **EVENT_DATA,
    "available_seats": 50,
}


@pytest.fixture
def client():
    app.dependency_overrides[get_db] = lambda: MagicMock()

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


# Test 1: Health check
def test_health(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


# Test 2: Create event
def test_create_event(client):
    with patch(
        "events_service.repository.create_event",
        return_value=EVENT_RESPONSE,
    ):
        response = client.post("/events", json=EVENT_DATA)

        assert response.status_code == 201
        assert response.json()["capacity"] == 50
        assert response.json()["available_seats"] == 50


# Test 3: Invalid capacity
def test_invalid_capacity(client):
    invalid_data = {**EVENT_DATA, "capacity": -5}

    response = client.post("/events", json=invalid_data)

    assert response.status_code == 422


# Test 4: List events
def test_get_all_events(client):
    with patch(
        "events_service.repository.get_all_events",
        return_value=[EVENT_RESPONSE],
    ):
        response = client.get("/events")

        assert response.status_code == 200
        assert len(response.json()) == 1


# Test 5: Get event
def test_get_event(client):
    with patch(
        "events_service.repository.get_event",
        return_value=EVENT_RESPONSE,
    ):
        response = client.get("/events/1")

        assert response.status_code == 200
        assert response.json()["id"] == 1


# Test 6: Event not found
def test_event_not_found(client):
    with patch(
        "events_service.repository.get_event",
        side_effect=EventNotFoundError("Event not found"),
    ):
        response = client.get("/events/999")

        assert response.status_code == 404


# Test 7: Update event
def test_update_event(client):
    updated_data = {**EVENT_DATA, "capacity": 100}

    updated_response = {
        "id": 1,
        **updated_data,
        "available_seats": 100,
    }

    with patch(
        "events_service.repository.update_event",
        return_value=updated_response,
    ):
        response = client.put(
            "/events/1",
            json=updated_data,
        )

        assert response.status_code == 200
        assert response.json()["capacity"] == 100


# Test 8: Delete event
def test_delete_event(client):
    with patch(
        "events_service.repository.delete_event",
        return_value=None,
    ):
        response = client.delete("/events/1")

        assert response.status_code == 204


# Test 9: Reserve seat
def test_reserve_seat(client):
    reservation = {
        "event_id": 1,
        "booking_id": BOOKING_ID,
        "status": "reserved",
        "available_seats": 49,
    }

    with patch(
        "events_service.repository.reserve_seat",
        return_value=reservation,
    ) as mock_reserve:

        response = client.post(
            "/events/1/reserve",
            json={
                "booking_id": BOOKING_ID,
                "quantity": 1,
            },
        )

        assert response.status_code == 200
        assert response.json()["status"] == "reserved"
        assert response.json()["available_seats"] == 49
        assert mock_reserve.call_args.args[1] == 1
        assert mock_reserve.call_args.args[2] == UUID(BOOKING_ID)


# Test 10: No available seats
def test_no_available_seats(client):
    with patch(
        "events_service.repository.reserve_seat",
        side_effect=EventConflictError("No available seats"),
    ):
        response = client.post(
            "/events/1/reserve",
            json={"booking_id": BOOKING_ID},
        )

        assert response.status_code == 409


# Test 11: Release seat
def test_release_seat(client):
    reservation = {
        "event_id": 1,
        "booking_id": BOOKING_ID,
        "status": "released",
        "available_seats": 50,
    }

    with patch(
        "events_service.repository.release_seat",
        return_value=reservation,
    ):
        response = client.post(
            "/events/1/release",
            json={"booking_id": BOOKING_ID},
        )

        assert response.status_code == 200
        assert response.json()["status"] == "released"
        assert response.json()["available_seats"] == 50


# Test 12: Reject multiple tickets
def test_invalid_quantity(client):
    response = client.post(
        "/events/1/reserve",
        json={
            "booking_id": BOOKING_ID,
            "quantity": 2,
        },
    )

    assert response.status_code == 422
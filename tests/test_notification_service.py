from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from database.connection import get_db
from notification_service.main import app
from notification_service import main
from notification_service import repository


NOTIFICATION_ID = "a3f25036-e990-4dcf-97c0-d20eab272019"

NOTIFICATION_RESPONSE = {
    "id": NOTIFICATION_ID,
    "event_message_id": "52f25036-e990-4dcf-97c0-d20eab272019",
    "booking_id": "550e8400-e29b-41d4-a716-446655440000",
    "event_id": 1,
    "user_id": 101,
    "message": "Your ticket booking has been confirmed.",
    "created_at": "2026-12-15T18:00:00Z",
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

    assert (
        response.json()["service"]
        == "notification-service"
    )


# Test 2: List all notifications
def test_get_all_notifications(client):

    with patch.object(
        repository,
        "get_all_notifications",
        return_value=[NOTIFICATION_RESPONSE],
    ):

        response = client.get("/notifications")

        assert response.status_code == 200
        assert len(response.json()) == 1
        assert response.json()[0]["id"] == NOTIFICATION_ID


# Test 3: Empty notification list
def test_empty_notifications(client):

    with patch.object(
        repository,
        "get_all_notifications",
        return_value=[],
    ):

        response = client.get("/notifications")

        assert response.status_code == 200
        assert response.json() == []


# Test 4: Get notification by ID
def test_get_notification(client):

    with patch.object(
        repository,
        "get_notification",
        return_value=NOTIFICATION_RESPONSE,
    ) as mock_get:

        response = client.get(
            f"/notifications/{NOTIFICATION_ID}"
        )

        assert response.status_code == 200
        assert response.json()["id"] == NOTIFICATION_ID

        assert (
            mock_get.call_args.args[1]
            == UUID(NOTIFICATION_ID)
        )


# Test 5: Notification not found
def test_notification_not_found(client):

    with patch.object(
        repository,
        "get_notification",
        side_effect=repository.NotificationNotFoundError(
            "Notification not found"
        ),
    ):

        response = client.get(
            f"/notifications/{NOTIFICATION_ID}"
        )

        assert response.status_code == 404


# Test 6: Invalid notification UUID
def test_invalid_notification_id(client):

    response = client.get(
        "/notifications/invalid-id"
    )

    assert response.status_code == 422


# Test 7: Get notifications for a user
def test_get_user_notifications(client):

    with patch.object(
        repository,
        "get_user_notifications",
        return_value=[NOTIFICATION_RESPONSE],
    ) as mock_get:

        response = client.get(
            "/notifications/user/101"
        )

        assert response.status_code == 200
        assert len(response.json()) == 1
        assert response.json()[0]["user_id"] == 101
        assert mock_get.call_args.args[1] == 101


# Test 8: User has no notifications
def test_user_without_notifications(client):

    with patch.object(
        repository,
        "get_user_notifications",
        return_value=[],
    ):

        response = client.get(
            "/notifications/user/999"
        )

        assert response.status_code == 200
        assert response.json() == []


# Test 9: Invalid user ID
def test_invalid_user_id(client):

    response = client.get(
        "/notifications/user/-1"
    )

    assert response.status_code == 422


# Test 10: Direct notification creation is not allowed
def test_notification_creation_not_allowed(client):

    response = client.post(
        "/notifications",
        json=NOTIFICATION_RESPONSE,
    )

    assert response.status_code == 405
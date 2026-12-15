import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest


# Run only when the real system is available
pytestmark = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION_TESTS") != "1",
    reason="Requires running Docker services",
)


EVENTS_URL = "http://127.0.0.1:8001"
BOOKING_URL = "http://127.0.0.1:8002"
NOTIFICATION_URL = "http://127.0.0.1:8003"

TIMEOUT = 30.0


# Create a fresh event for each test
def create_event(capacity):

    event_data = {
        "name": f"Integration Test {uuid4()}",
        "location": "Test Hall",
        "date": (
            datetime.now(timezone.utc)
            + timedelta(days=30)
        ).isoformat(),
        "capacity": capacity,
    }

    response = httpx.post(
        f"{EVENTS_URL}/events",
        json=event_data,
        timeout=TIMEOUT,
    )

    assert response.status_code == 201, response.text

    return response.json()


# Submit a booking with safe retries
def create_booking(event_id, user_id, key=None):

    key = key or str(uuid4())

    for attempt in range(5):

        response = httpx.post(
            f"{BOOKING_URL}/bookings",
            json={
                "event_id": event_id,
                "user_id": user_id,
            },
            headers={
                "Idempotency-Key": key,
            },
            timeout=TIMEOUT,
        )

        if response.status_code not in (
            502, 503, 504
        ):
            return response

        if attempt < 4:
            time.sleep(0.5)

    return response


# Retrieve the current event state
def get_event(event_id):

    response = httpx.get(
        f"{EVENTS_URL}/events/{event_id}",
        timeout=TIMEOUT,
    )

    assert response.status_code == 200

    return response.json()


# Wait for an asynchronous notification
def wait_for_notification(booking_id):

    deadline = time.monotonic() + 30

    while time.monotonic() < deadline:

        response = httpx.get(
            f"{NOTIFICATION_URL}/notifications",
            timeout=5,
        )

        if response.status_code == 200:

            notifications = response.json()

            for notification in notifications:

                if notification["booking_id"] == booking_id:
                    return notification

        time.sleep(1)

    pytest.fail("Booking notification was not received")


# Test 1: All services are running
def test_services_health():

    services = [
        (EVENTS_URL, "events-service"),
        (BOOKING_URL, "booking-service"),
        (NOTIFICATION_URL, "notification-service"),
    ]

    for url, service_name in services:

        response = httpx.get(
            f"{url}/health",
            timeout=TIMEOUT,
        )

        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert response.json()["service"] == service_name


# Test 2: Complete booking lifecycle
def test_complete_booking_lifecycle():

    event = create_event(capacity=5)

    response = create_booking(
        event["id"],
        user_id=101,
    )

    assert response.status_code == 201, response.text

    booking = response.json()

    assert booking["status"] == "confirmed"

    updated_event = get_event(event["id"])

    assert updated_event["available_seats"] == 4

    # Verify asynchronous notification delivery
    notification = wait_for_notification(
        booking["id"]
    )

    assert notification["user_id"] == 101
    assert notification["event_id"] == event["id"]

    # Cancel the booking
    response = httpx.delete(
        f"{BOOKING_URL}/bookings/{booking['id']}",
        timeout=TIMEOUT,
    )

    assert response.status_code == 204, response.text

    updated_event = get_event(event["id"])

    assert updated_event["available_seats"] == 5

    # Verify stored booking state
    response = httpx.get(
        f"{BOOKING_URL}/bookings/{booking['id']}",
        timeout=TIMEOUT,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


# Test 3: Real idempotency and key conflict
def test_duplicate_booking_request():

    event = create_event(capacity=5)

    key = str(uuid4())

    first = create_booking(
        event["id"],
        user_id=102,
        key=key,
    )

    second = create_booking(
        event["id"],
        user_id=102,
        key=key,
    )

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text

    assert first.json()["id"] == second.json()["id"]

    updated_event = get_event(event["id"])

    assert updated_event["available_seats"] == 4

    # Reusing the same key with different data
    conflict = create_booking(
        event["id"],
        user_id=999,
        key=key,
    )

    assert conflict.status_code == 409

    assert get_event(event["id"])["available_seats"] == 4


# Test 4: Concurrent requests for the last seat
def test_concurrent_last_seat():

    event = create_event(capacity=1)

    def book(user_id):

        return create_booking(
            event["id"],
            user_id=user_id,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:

        responses = list(
            executor.map(book, [201, 202])
        )

    status_codes = sorted(
        response.status_code
        for response in responses
    )

    assert status_codes == [201, 409], [
        response.text for response in responses
    ]

    updated_event = get_event(event["id"])

    assert updated_event["available_seats"] == 0
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest


pytestmark = pytest.mark.skipif(
    os.getenv("RUN_FAULT_TESTS") != "1",
    reason="Requires running Docker services",
)


EVENTS_URL = "http://127.0.0.1:8001"
BOOKING_URL = "http://127.0.0.1:8002"
NOTIFICATION_URL = "http://127.0.0.1:8003"

TIMEOUT = 30.0


# Control a Docker Compose service
def docker_command(action, service):

    subprocess.run(
        ["docker", "compose", action, service],
        check=True,
        timeout=120,
    )


# Wait for a service to become available
def wait_for_service(url):

    deadline = time.monotonic() + 60

    while time.monotonic() < deadline:

        try:

            response = httpx.get(
                f"{url}/health",
                timeout=2,
            )

            if response.status_code == 200:
                return

        except httpx.RequestError:
            pass

        time.sleep(1)

    pytest.fail(f"Service did not recover: {url}")


# Create a fresh test event
def create_event(capacity=5):

    response = httpx.post(
        f"{EVENTS_URL}/events",
        json={
            "name": f"Fault Test {uuid4()}",
            "location": "Test Hall",
            "date": (
                datetime.now(timezone.utc)
                + timedelta(days=30)
            ).isoformat(),
            "capacity": capacity,
        },
        timeout=TIMEOUT,
    )

    assert response.status_code == 201, response.text

    return response.json()


# Send one booking request
def submit_booking(event_id, user_id, key):

    return httpx.post(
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


# Safely retry a booking
def create_booking(event_id, user_id, key):

    for attempt in range(5):

        response = submit_booking(
            event_id,
            user_id,
            key,
        )

        if response.status_code not in (
            502, 503, 504
        ):
            return response

        if attempt < 4:
            time.sleep(1)

    return response


# Retrieve available seats
def available_seats(event_id):

    response = httpx.get(
        f"{EVENTS_URL}/events/{event_id}",
        timeout=TIMEOUT,
    )

    assert response.status_code == 200

    return response.json()["available_seats"]


# Wait for notification delivery
def wait_for_notification(booking_id):

    deadline = time.monotonic() + 60

    while time.monotonic() < deadline:

        try:

            response = httpx.get(
                f"{NOTIFICATION_URL}/notifications",
                timeout=5,
            )

            if response.status_code == 200:

                for notification in response.json():

                    if notification["booking_id"] == booking_id:
                        return notification

        except httpx.RequestError:
            pass

        time.sleep(1)

    pytest.fail("Notification was not recovered")


# Test 1: Booking continues during notification outage
def test_notification_service_failure():

    event = create_event()

    try:

        docker_command(
            "stop",
            "notification-service",
        )

        response = create_booking(
            event["id"],
            501,
            str(uuid4()),
        )

        assert response.status_code == 201, response.text

        booking_id = response.json()["id"]

        assert available_seats(event["id"]) == 4

    finally:

        docker_command(
            "start",
            "notification-service",
        )

        wait_for_service(NOTIFICATION_URL)

    notification = wait_for_notification(
        booking_id
    )

    assert notification["user_id"] == 501


# Test 2: Redis failure does not prevent booking
def test_redis_failure_and_outbox_recovery():

    event = create_event()

    try:

        docker_command("stop", "redis")

        response = create_booking(
            event["id"],
            502,
            str(uuid4()),
        )

        assert response.status_code == 201, response.text

        booking_id = response.json()["id"]

        assert available_seats(event["id"]) == 4

    finally:

        docker_command("start", "redis")

    notification = wait_for_notification(
        booking_id
    )

    assert notification["user_id"] == 502


# Test 3: Recover booking after Events Service failure
def test_events_service_failure_and_recovery():

    event = create_event()

    key = str(uuid4())

    try:

        docker_command(
            "stop",
            "events-service",
        )

        response = submit_booking(
            event["id"],
            503,
            key,
        )

        assert response.status_code in (
            503, 504
        ), response.text

    finally:

        docker_command(
            "start",
            "events-service",
        )

        wait_for_service(EVENTS_URL)

    # Retry using the original idempotency key
    response = create_booking(
        event["id"],
        503,
        key,
    )

    assert response.status_code == 201, response.text

    booking = response.json()

    assert booking["status"] == "confirmed"

    assert available_seats(event["id"]) == 4

    duplicate = create_booking(
        event["id"],
        503,
        key,
    )

    assert duplicate.status_code == 201
    assert duplicate.json()["id"] == booking["id"]

    assert available_seats(event["id"]) == 4
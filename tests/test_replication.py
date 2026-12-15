import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from uuid import uuid4

import httpx
import pytest


pytestmark = pytest.mark.skipif(
    os.getenv("RUN_REPLICATION_TESTS") != "1",
    reason="Requires Docker replication profile",
)


EVENTS_PRIMARY = "http://127.0.0.1:8001"
EVENTS_REPLICA = "http://127.0.0.1:8011"

BOOKING_PRIMARY = "http://127.0.0.1:8002"
BOOKING_REPLICA = "http://127.0.0.1:8012"

TIMEOUT = 30.0


# Create a fresh test event
def create_event(capacity):

    response = httpx.post(
        f"{EVENTS_PRIMARY}/events",
        json={
            "name": f"Replication Test {uuid4()}",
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


# Retrieve an event from a selected replica
def get_event(service_url, event_id):

    response = httpx.get(
        f"{service_url}/events/{event_id}",
        timeout=TIMEOUT,
    )

    assert response.status_code == 200

    return response.json()


# Submit a booking through a selected replica
def create_booking(
    service_url,
    event_id,
    user_id,
    key,
):

    for attempt in range(5):

        response = httpx.post(
            f"{service_url}/bookings",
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


# Test 1: Verify all service replicas are running
def test_replica_health():

    urls = [
        EVENTS_PRIMARY,
        EVENTS_REPLICA,
        BOOKING_PRIMARY,
        BOOKING_REPLICA,
    ]

    for url in urls:

        response = httpx.get(
            f"{url}/health",
            timeout=TIMEOUT,
        )

        assert response.status_code == 200
        assert response.json()["status"] == "ok"


# Test 2: Verify shared event data
def test_shared_event_state():

    event = create_event(capacity=5)

    primary = get_event(
        EVENTS_PRIMARY,
        event["id"],
    )

    replica = get_event(
        EVENTS_REPLICA,
        event["id"],
    )

    assert primary == replica
    assert replica["available_seats"] == 5


# Test 3: Concurrent booking across service replicas
def test_concurrent_booking_across_replicas():

    event = create_event(capacity=1)

    barrier = Barrier(2)

    def book(service_url, user_id):

        barrier.wait(timeout=10)

        return create_booking(
            service_url,
            event["id"],
            user_id,
            str(uuid4()),
        )

    with ThreadPoolExecutor(max_workers=2) as executor:

        first = executor.submit(
            book,
            BOOKING_PRIMARY,
            301,
        )

        second = executor.submit(
            book,
            BOOKING_REPLICA,
            302,
        )

        responses = [
            first.result(),
            second.result(),
        ]

    status_codes = sorted(
        response.status_code
        for response in responses
    )

    assert status_codes == [201, 409], [
        response.text for response in responses
    ]

    primary = get_event(
        EVENTS_PRIMARY,
        event["id"],
    )

    replica = get_event(
        EVENTS_REPLICA,
        event["id"],
    )

    assert primary["available_seats"] == 0
    assert replica["available_seats"] == 0


# Test 4: Idempotency across booking replicas
def test_idempotency_across_replicas():

    event = create_event(capacity=5)

    key = str(uuid4())

    barrier = Barrier(2)

    def book(service_url):

        barrier.wait(timeout=10)

        return create_booking(
            service_url,
            event["id"],
            401,
            key,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:

        first_task = executor.submit(
            book,
            BOOKING_PRIMARY,
        )

        second_task = executor.submit(
            book,
            BOOKING_REPLICA,
        )

        first = first_task.result()
        second = second_task.result()

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text

    assert first.json()["id"] == second.json()["id"]

    primary = get_event(
        EVENTS_PRIMARY,
        event["id"],
    )

    replica = get_event(
        EVENTS_REPLICA,
        event["id"],
    )

    assert primary["available_seats"] == 4
    assert replica["available_seats"] == 4
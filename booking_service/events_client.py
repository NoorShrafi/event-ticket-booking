import os
import time
from uuid import UUID

import httpx
from dotenv import load_dotenv


load_dotenv()

EVENTS_SERVICE_URL = os.getenv(
    "EVENTS_SERVICE_URL",
    "http://localhost:8001",
).rstrip("/")

HTTP_TIMEOUT = float(
    os.getenv("HTTP_TIMEOUT", "2.0")
)

MAX_RETRIES = int(
    os.getenv("MAX_RETRIES", "2")
)

RETRY_BACKOFF = float(
    os.getenv("RETRY_BACKOFF", "0.5")
)

RETRYABLE_STATUS_CODES = {
    500, 502, 503, 504
}


class EventsServiceError(Exception):

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


# Execute a single HTTP request
def send_once(method: str, path: str, payload=None):

    url = f"{EVENTS_SERVICE_URL}{path}"

    try:
        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            response = client.request(
                method=method,
                url=url,
                json=payload,
            )

    except httpx.TimeoutException as exc:
        raise EventsServiceError(
            504,
            "Events Service request timed out",
        ) from exc

    except httpx.RequestError as exc:
        raise EventsServiceError(
            503,
            "Events Service unavailable",
        ) from exc

    if response.status_code >= 400:

        try:
            body = response.json()
            detail = body.get("detail", response.text)

        except (ValueError, AttributeError):
            detail = response.text

        raise EventsServiceError(
            response.status_code,
            str(detail),
        )

    try:
        result = response.json()

        if not isinstance(result, dict):
            raise ValueError("Expected a JSON object")

        return result

    except ValueError as exc:
        raise EventsServiceError(
            502,
            "Invalid response from Events Service",
        ) from exc


# Send a request with exponential backoff
def send_request(method: str, path: str, payload=None):

    for attempt in range(MAX_RETRIES + 1):

        try:
            return send_once(method, path, payload)

        except EventsServiceError as exc:

            if exc.status_code not in RETRYABLE_STATUS_CODES:
                raise

            if attempt >= MAX_RETRIES:
                raise

            delay = RETRY_BACKOFF * (2 ** attempt)

            time.sleep(delay)


# Get event details
def get_event(event_id: int):
    return send_request(
        "GET",
        f"/events/{event_id}",
    )


# Reserve one seat
def reserve_seat(event_id: int, booking_id: UUID):
    return send_request(
        "POST",
        f"/events/{event_id}/reserve",
        {
            "booking_id": str(booking_id),
            "quantity": 1,
        },
    )


# Release one reserved seat
def release_seat(event_id: int, booking_id: UUID):
    return send_request(
        "POST",
        f"/events/{event_id}/release",
        {
            "booking_id": str(booking_id),
            "quantity": 1,
        },
    )
from unittest.mock import patch, call
from uuid import UUID

import pytest

from booking_service import events_client
from booking_service.events_client import EventsServiceError


BOOKING_ID = UUID(
    "550e8400-e29b-41d4-a716-446655440000"
)

SUCCESS_RESPONSE = {
    "event_id": 1,
    "booking_id": str(BOOKING_ID),
    "status": "reserved",
    "available_seats": 49,
}


# Test 1: Successful first attempt
def test_successful_request():
    with patch(
        "booking_service.events_client.send_once",
        return_value=SUCCESS_RESPONSE,
    ) as mock_send:
        with patch(
            "booking_service.events_client.time.sleep"
        ) as mock_sleep:

            result = events_client.reserve_seat(
                1, BOOKING_ID
            )

            assert result == SUCCESS_RESPONSE
            assert mock_send.call_count == 1
            mock_sleep.assert_not_called()


# Test 2: Recover after a temporary failure
def test_retry_after_temporary_failure():
    with patch(
        "booking_service.events_client.send_once",
        side_effect=[
            EventsServiceError(503, "Unavailable"),
            SUCCESS_RESPONSE,
        ],
    ) as mock_send:
        with patch(
            "booking_service.events_client.time.sleep"
        ) as mock_sleep:

            result = events_client.reserve_seat(
                1, BOOKING_ID
            )

            assert result == SUCCESS_RESPONSE
            assert mock_send.call_count == 2
            mock_sleep.assert_called_once_with(0.5)


# Test 3: Verify exponential backoff
def test_exponential_backoff():
    with patch(
        "booking_service.events_client.send_once",
        side_effect=[
            EventsServiceError(504, "Timeout"),
            EventsServiceError(503, "Unavailable"),
            SUCCESS_RESPONSE,
        ],
    ) as mock_send:
        with patch(
            "booking_service.events_client.time.sleep"
        ) as mock_sleep:

            result = events_client.reserve_seat(
                1, BOOKING_ID
            )

            assert result == SUCCESS_RESPONSE
            assert mock_send.call_count == 3

            assert mock_sleep.call_args_list == [
                call(0.5),
                call(1.0),
            ]


# Test 4: Maximum retries reached
def test_maximum_retries():
    with patch(
        "booking_service.events_client.send_once",
        side_effect=EventsServiceError(
            503, "Unavailable"
        ),
    ) as mock_send:
        with patch(
            "booking_service.events_client.time.sleep"
        ) as mock_sleep:

            with pytest.raises(
                EventsServiceError
            ) as error:
                events_client.reserve_seat(
                    1, BOOKING_ID
                )

            assert error.value.status_code == 503
            assert mock_send.call_count == 3
            assert mock_sleep.call_count == 2


# Test 5: Do not retry permanent errors
@pytest.mark.parametrize(
    "status_code",
    [400, 404, 409, 422],
)
def test_no_retry_for_permanent_errors(status_code):
    with patch(
        "booking_service.events_client.send_once",
        side_effect=EventsServiceError(
            status_code, "Permanent error"
        ),
    ) as mock_send:
        with patch(
            "booking_service.events_client.time.sleep"
        ) as mock_sleep:

            with pytest.raises(EventsServiceError):
                events_client.reserve_seat(
                    1, BOOKING_ID
                )

            assert mock_send.call_count == 1
            mock_sleep.assert_not_called()


# Test 6: Preserve booking ID during retries
def test_booking_id_preserved():
    with patch(
        "booking_service.events_client.send_once",
        side_effect=[
            EventsServiceError(504, "Timeout"),
            EventsServiceError(503, "Unavailable"),
            SUCCESS_RESPONSE,
        ],
    ) as mock_send:
        with patch(
            "booking_service.events_client.time.sleep"
        ):

            events_client.reserve_seat(
                1, BOOKING_ID
            )

            expected_call = call(
                "POST",
                "/events/1/reserve",
                {
                    "booking_id": str(BOOKING_ID),
                    "quantity": 1,
                },
            )

            assert mock_send.call_args_list == [
                expected_call,
                expected_call,
                expected_call,
            ]
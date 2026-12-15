import json
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from redis.exceptions import RedisError

from booking_service import outbox
from booking_service import recovery
from booking_service import repository
from booking_service import service


BOOKING_ID = UUID(
    "550e8400-e29b-41d4-a716-446655440000"
)

EVENT_MESSAGE_ID = UUID(
    "52f25036-e990-4dcf-97c0-d20eab272019"
)

EVENT_PAYLOAD = {
    "event_message_id": str(EVENT_MESSAGE_ID),
    "event_type": "booking.confirmed",
    "booking_id": str(BOOKING_ID),
    "event_id": 1,
    "user_id": 101,
    "created_at": "2026-12-13T18:00:00Z",
}

OUTBOX_EVENT = {
    "event_message_id": EVENT_MESSAGE_ID,
    "booking_id": BOOKING_ID,
    "payload": EVENT_PAYLOAD,
    "published": False,
    "attempts": 0,
}

PENDING_BOOKING = {
    "id": BOOKING_ID,
    "event_id": 1,
    "user_id": 101,
    "status": "pending",
}

CANCELLING_BOOKING = {
    **PENDING_BOOKING,
    "status": "cancelling",
}


@pytest.fixture
def db():
    return MagicMock()


# Test 1: Successfully publish an event
def test_publish_event(db):

    db.execute.return_value.mappings().first.return_value = (
        OUTBOX_EVENT
    )

    with patch.object(
        outbox.redis_client,
        "xadd",
        return_value="1234567890-0",
    ) as mock_publish:

        result = outbox.publish_next_event(db)

        assert result is True
        mock_publish.assert_called_once()

        stream, message = mock_publish.call_args.args

        assert stream == outbox.REDIS_STREAM
        assert json.loads(message["payload"]) == EVENT_PAYLOAD

        assert db.execute.call_count == 2

        update_query = str(
            db.execute.call_args.args[0]
        )

        assert "published = TRUE" in update_query


# Test 2: No unpublished events
def test_no_pending_events(db):

    db.execute.return_value.mappings().first.return_value = None

    with patch.object(
        outbox.redis_client,
        "xadd",
    ) as mock_publish:

        result = outbox.publish_next_event(db)

        assert result is False
        mock_publish.assert_not_called()


# Test 3: Redis failure preserves the event
def test_redis_failure(db):

    db.execute.return_value.mappings().first.return_value = (
        OUTBOX_EVENT
    )

    with patch.object(
        outbox.redis_client,
        "xadd",
        side_effect=RedisError("Redis unavailable"),
    ):

        result = outbox.publish_next_event(db)

        assert result is False
        assert db.execute.call_count == 2

        update_query = str(
            db.execute.call_args.args[0]
        )

        assert "attempts = attempts + 1" in update_query
        assert "published = TRUE" not in update_query


# Test 4: Publish multiple pending events
def test_publish_batch():

    with patch.object(
        outbox,
        "SessionLocal",
    ), patch.object(
        outbox,
        "publish_next_event",
        side_effect=[True, True, False],
    ) as mock_publish:

        result = outbox.publish_pending_events()

        assert result == 2
        assert mock_publish.call_count == 3


# Test 5: Respect the batch limit
def test_publish_batch_limit():

    with patch.object(
        outbox,
        "SessionLocal",
    ), patch.object(
        outbox,
        "publish_next_event",
        return_value=True,
    ) as mock_publish:

        result = outbox.publish_pending_events(
            batch_size=3
        )

        assert result == 3
        assert mock_publish.call_count == 3


# Test 6: Recover a pending booking
def test_recover_pending_booking():

    confirmed_booking = {
        **PENDING_BOOKING,
        "status": "confirmed",
    }

    with patch.object(
        recovery,
        "SessionLocal",
    ), patch.object(
        repository,
        "get_incomplete_bookings",
        return_value=[PENDING_BOOKING],
    ), patch.object(
        repository,
        "get_booking",
        return_value=PENDING_BOOKING,
    ), patch.object(
        service,
        "process_pending_booking",
        return_value=confirmed_booking,
    ) as mock_recover:

        result = recovery.recover_pending_operations()

        assert result == 1
        mock_recover.assert_called_once()

        assert (
            mock_recover.call_args.args[1]["id"]
            == BOOKING_ID
        )


# Test 7: Recover a pending cancellation
def test_recover_pending_cancellation():

    cancelled_booking = {
        **CANCELLING_BOOKING,
        "status": "cancelled",
    }

    with patch.object(
        recovery,
        "SessionLocal",
    ), patch.object(
        repository,
        "get_incomplete_bookings",
        return_value=[CANCELLING_BOOKING],
    ), patch.object(
        repository,
        "get_booking",
        return_value=CANCELLING_BOOKING,
    ), patch.object(
        service,
        "process_cancellation",
        return_value=cancelled_booking,
    ) as mock_cancel:

        result = recovery.recover_pending_operations()

        assert result == 1
        mock_cancel.assert_called_once()


# Test 8: Recovery fails temporarily
def test_recovery_temporary_failure():

    with patch.object(
        recovery,
        "SessionLocal",
    ), patch.object(
        repository,
        "get_incomplete_bookings",
        return_value=[PENDING_BOOKING],
    ), patch.object(
        repository,
        "get_booking",
        return_value=PENDING_BOOKING,
    ), patch.object(
        service,
        "process_pending_booking",
        side_effect=service.BookingServiceError(
            503,
            "Events Service unavailable",
        ),
    ), patch.object(
        repository,
        "fail_booking",
    ) as mock_fail:

        result = recovery.recover_pending_operations()

        assert result == 0
        mock_fail.assert_not_called()


# Test 9: No incomplete bookings
def test_no_incomplete_bookings():

    with patch.object(
        recovery,
        "SessionLocal",
    ), patch.object(
        repository,
        "get_incomplete_bookings",
        return_value=[],
    ), patch.object(
        service,
        "process_pending_booking",
    ) as mock_recover:

        result = recovery.recover_pending_operations()

        assert result == 0
        mock_recover.assert_not_called()


# Test 10: Skip an already completed booking
def test_skip_completed_booking():

    confirmed_booking = {
        **PENDING_BOOKING,
        "status": "confirmed",
    }

    with patch.object(
        recovery,
        "SessionLocal",
    ), patch.object(
        repository,
        "get_incomplete_bookings",
        return_value=[PENDING_BOOKING],
    ), patch.object(
        repository,
        "get_booking",
        return_value=confirmed_booking,
    ), patch.object(
        service,
        "process_pending_booking",
    ) as mock_recover:

        result = recovery.recover_pending_operations()

        assert result == 0
        mock_recover.assert_not_called()
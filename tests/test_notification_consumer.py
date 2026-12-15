import json
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from redis.exceptions import ResponseError

from notification_service import consumer
from notification_service import repository


MESSAGE_ID = "1234567890-0"

EVENT_PAYLOAD = {
    "event_message_id": "52f25036-e990-4dcf-97c0-d20eab272019",
    "event_type": "booking.confirmed",
    "booking_id": "550e8400-e29b-41d4-a716-446655440000",
    "event_id": 1,
    "user_id": 101,
    "created_at": "2026-12-15T18:00:00Z",
}

MESSAGE_FIELDS = {
    "payload": json.dumps(EVENT_PAYLOAD)
}

NOTIFICATION = {
    "id": UUID("a3f25036-e990-4dcf-97c0-d20eab272019"),
    **EVENT_PAYLOAD,
    "message": "Your ticket booking has been confirmed.",
}


@pytest.fixture
def mock_redis():

    with patch.object(
        consumer,
        "redis_client",
    ) as client:

        yield client


# Test 1: Create consumer group
def test_create_consumer_group(mock_redis):

    consumer.ensure_consumer_group()

    mock_redis.xgroup_create.assert_called_once_with(
        name=consumer.REDIS_STREAM,
        groupname=consumer.CONSUMER_GROUP,
        id="0",
        mkstream=True,
    )


# Test 2: Existing consumer group
def test_existing_consumer_group(mock_redis):

    mock_redis.xgroup_create.side_effect = (
        ResponseError("BUSYGROUP Consumer Group already exists")
    )

    consumer.ensure_consumer_group()


# Test 3: Unexpected Redis error
def test_consumer_group_error(mock_redis):

    mock_redis.xgroup_create.side_effect = (
        ResponseError("Unexpected Redis error")
    )

    with pytest.raises(ResponseError):

        consumer.ensure_consumer_group()


# Test 4: Process a valid booking event
def test_process_valid_message(mock_redis):

    with patch.object(
        consumer,
        "SessionLocal",
    ), patch.object(
        repository,
        "create_notification",
        return_value=(NOTIFICATION, True),
    ) as mock_create:

        result = consumer.process_message(
            MESSAGE_ID,
            MESSAGE_FIELDS,
        )

        assert result is True

        mock_create.assert_called_once()

        notification = mock_create.call_args.args[1]

        assert notification.user_id == 101
        assert notification.event_id == 1

        assert str(
            notification.event_message_id
        ) == EVENT_PAYLOAD["event_message_id"]

        mock_redis.xack.assert_called_once_with(
            consumer.REDIS_STREAM,
            consumer.CONSUMER_GROUP,
            MESSAGE_ID,
        )


# Test 5: Process a duplicate event
def test_duplicate_message(mock_redis):

    with patch.object(
        consumer,
        "SessionLocal",
    ), patch.object(
        repository,
        "create_notification",
        return_value=(NOTIFICATION, False),
    ) as mock_create:

        result = consumer.process_message(
            MESSAGE_ID,
            MESSAGE_FIELDS,
        )

        assert result is True

        mock_create.assert_called_once()
        mock_redis.xack.assert_called_once()


# Test 6: Database failure prevents acknowledgment
def test_database_failure(mock_redis):

    with patch.object(
        consumer,
        "SessionLocal",
    ), patch.object(
        repository,
        "create_notification",
        side_effect=RuntimeError(
            "Database unavailable"
        ),
    ):

        with pytest.raises(RuntimeError):

            consumer.process_message(
                MESSAGE_ID,
                MESSAGE_FIELDS,
            )

        mock_redis.xack.assert_not_called()


# Test 7: Invalid event type
def test_invalid_event_type(mock_redis):

    invalid_payload = {
        **EVENT_PAYLOAD,
        "event_type": "invalid.event",
    }

    with patch.object(
        repository,
        "create_notification",
    ) as mock_create:

        result = consumer.process_message(
            MESSAGE_ID,
            {
                "payload": json.dumps(
                    invalid_payload
                )
            },
        )

        assert result is False

        mock_create.assert_not_called()
        mock_redis.xadd.assert_called_once()
        mock_redis.xack.assert_called_once()

        assert (
            mock_redis.xadd.call_args.args[0]
            == consumer.DEAD_LETTER_STREAM
        )


# Test 8: Missing payload
def test_missing_payload(mock_redis):

    result = consumer.process_message(
        MESSAGE_ID,
        {},
    )

    assert result is False

    mock_redis.xadd.assert_called_once()
    mock_redis.xack.assert_called_once()


# Test 9: Invalid JSON
def test_invalid_json(mock_redis):

    result = consumer.process_message(
        MESSAGE_ID,
        {"payload": "invalid-json"},
    )

    assert result is False

    mock_redis.xadd.assert_called_once()
    mock_redis.xack.assert_called_once()


# Test 10: Consume new messages
def test_consume_new_messages(mock_redis):

    mock_redis.xreadgroup.return_value = [
        (
            consumer.REDIS_STREAM,
            [(MESSAGE_ID, MESSAGE_FIELDS)],
        )
    ]

    with patch.object(
        consumer,
        "process_message",
        return_value=True,
    ) as mock_process:

        result = consumer.consume_new_messages()

        assert result == 1

        mock_process.assert_called_once_with(
            MESSAGE_ID,
            MESSAGE_FIELDS,
        )


# Test 11: No new messages
def test_no_new_messages(mock_redis):

    mock_redis.xreadgroup.return_value = []

    with patch.object(
        consumer,
        "process_message",
    ) as mock_process:

        result = consumer.consume_new_messages()

        assert result == 0

        mock_process.assert_not_called()


# Test 12: Message processing failure
def test_message_processing_failure(mock_redis):

    mock_redis.xreadgroup.return_value = [
        (
            consumer.REDIS_STREAM,
            [(MESSAGE_ID, MESSAGE_FIELDS)],
        )
    ]

    with patch.object(
        consumer,
        "process_message",
        side_effect=RuntimeError(
            "Processing failed"
        ),
    ):

        result = consumer.consume_new_messages()

        assert result == 0


# Test 13: Recover pending messages
def test_recover_pending_messages(mock_redis):

    mock_redis.xautoclaim.return_value = [
        "0-0",
        [(MESSAGE_ID, MESSAGE_FIELDS)],
        [],
    ]

    with patch.object(
        consumer,
        "process_message",
        return_value=True,
    ) as mock_process:

        result = consumer.recover_pending_messages()

        assert result == 1

        mock_process.assert_called_once_with(
            MESSAGE_ID,
            MESSAGE_FIELDS,
        )

        mock_redis.xautoclaim.assert_called_once_with(
            name=consumer.REDIS_STREAM,
            groupname=consumer.CONSUMER_GROUP,
            consumername=consumer.CONSUMER_NAME,
            min_idle_time=consumer.MIN_IDLE_TIME,
            start_id="0-0",
            count=10,
        )


# Test 14: No pending messages
def test_no_pending_messages(mock_redis):

    mock_redis.xautoclaim.return_value = [
        "0-0",
        [],
        [],
    ]

    with patch.object(
        consumer,
        "process_message",
    ) as mock_process:

        result = consumer.recover_pending_messages()

        assert result == 0

        mock_process.assert_not_called()


# Test 15: Pending message recovery failure
def test_pending_recovery_failure(mock_redis):

    mock_redis.xautoclaim.return_value = [
        "0-0",
        [(MESSAGE_ID, MESSAGE_FIELDS)],
        [],
    ]

    with patch.object(
        consumer,
        "process_message",
        side_effect=RuntimeError(
            "Database still unavailable"
        ),
    ):

        result = consumer.recover_pending_messages()

        assert result == 0


# Test 16: Acknowledge after database operation
def test_acknowledgment_order(mock_redis):

    operations = MagicMock()

    operations.store.return_value = (
        NOTIFICATION,
        True,
    )

    mock_redis.xack.side_effect = operations.ack

    with patch.object(
        consumer,
        "SessionLocal",
    ), patch.object(
        repository,
        "create_notification",
        side_effect=operations.store,
    ):

        consumer.process_message(
            MESSAGE_ID,
            MESSAGE_FIELDS,
        )

        operation_names = [
            call[0]
            for call in operations.mock_calls
        ]

        assert operation_names == [
            "store",
            "ack",
        ]


# Test 17: Dead letter failure prevents acknowledgment
def test_dead_letter_failure(mock_redis):

    mock_redis.xadd.side_effect = RuntimeError(
        "Redis unavailable"
    )

    with pytest.raises(RuntimeError):

        consumer.process_message(
            MESSAGE_ID,
            {"payload": "invalid-json"},
        )

    mock_redis.xack.assert_not_called()
 
 # Test 18: Continue recovery from the next cursor
def test_recovery_cursor_progress(mock_redis, monkeypatch):

    monkeypatch.setattr(
        consumer, "recovery_cursor", "0-0"
    )

    mock_redis.xautoclaim.side_effect = [
        ["1234567890-1", [], []],
        ["1234567890-2", [], []],
    ]

    consumer.recover_pending_messages()

    assert consumer.recovery_cursor == "1234567890-1"

    consumer.recover_pending_messages()

    assert consumer.recovery_cursor == "1234567890-2"

    calls = mock_redis.xautoclaim.call_args_list

    assert calls[0].kwargs["start_id"] == "0-0"
    assert calls[1].kwargs["start_id"] == "1234567890-1"


# Test 19: Reset cursor after completing a scan
def test_recovery_cursor_reset(mock_redis, monkeypatch):

    monkeypatch.setattr(
        consumer,
        "recovery_cursor",
        "1234567890-2",
    )

    mock_redis.xautoclaim.return_value = [
        "0-0",
        [],
        [],
    ]

    consumer.recover_pending_messages()

    assert consumer.recovery_cursor == "0-0"


# Test 20: Preserve cursor when Redis fails
def test_recovery_cursor_redis_failure(
    mock_redis, monkeypatch
):

    monkeypatch.setattr(
        consumer,
        "recovery_cursor",
        "1234567890-1",
    )

    mock_redis.xautoclaim.side_effect = (
        RuntimeError("Redis unavailable")
    )

    with pytest.raises(RuntimeError):
        consumer.recover_pending_messages()

    assert consumer.recovery_cursor == "1234567890-1"


# Test 21: Continue scanning after message failure
def test_recovery_cursor_message_failure(
    mock_redis, monkeypatch
):

    monkeypatch.setattr(
        consumer, "recovery_cursor", "0-0"
    )

    mock_redis.xautoclaim.return_value = [
        "1234567890-1",
        [(MESSAGE_ID, MESSAGE_FIELDS)],
        [],
    ]

    with patch.object(
        consumer,
        "process_message",
        side_effect=RuntimeError("Database unavailable"),
    ):

        result = consumer.recover_pending_messages()

        assert result == 0

        assert (
            consumer.recovery_cursor
            == "1234567890-1"
        )

        mock_redis.xack.assert_not_called()
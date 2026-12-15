from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest

from booking_service import locking


BOOKING_ID = UUID(
    "550e8400-e29b-41d4-a716-446655440000"
)

OTHER_BOOKING_ID = UUID(
    "550e8400-e29b-41d4-a716-446655440001"
)


@pytest.fixture
def mock_connection():

    with patch.object(
        locking,
        "engine",
    ) as mock_engine:

        transaction = mock_engine.begin.return_value

        connection = MagicMock()

        transaction.__enter__.return_value = (
            connection
        )

        transaction.__exit__.return_value = False

        yield mock_engine, connection


# Test 1: Same booking generates the same lock key
def test_stable_lock_key():

    first_key = locking.get_lock_key(BOOKING_ID)
    second_key = locking.get_lock_key(BOOKING_ID)

    assert first_key == second_key


# Test 2: Different sample bookings generate different keys
def test_different_booking_keys():

    first_key = locking.get_lock_key(BOOKING_ID)

    second_key = locking.get_lock_key(
        OTHER_BOOKING_ID
    )

    assert first_key != second_key


# Test 3: Lock key fits PostgreSQL BIGINT
def test_lock_key_range():

    key = locking.get_lock_key(BOOKING_ID)

    assert isinstance(key, int)
    assert -(2 ** 63) <= key <= (2 ** 63) - 1


# Test 4: Successfully acquire a lock
def test_lock_acquired(mock_connection):

    mock_engine, connection = mock_connection

    connection.execute.return_value.scalar_one.return_value = (
        True
    )

    with locking.booking_lock(BOOKING_ID) as acquired:

        assert acquired is True

    mock_engine.begin.assert_called_once()
    connection.execute.assert_called_once()

    query, parameters = connection.execute.call_args.args

    assert "pg_try_advisory_xact_lock" in str(query)

    assert parameters["lock_key"] == (
        locking.get_lock_key(BOOKING_ID)
    )


# Test 5: Lock is held by another replica
def test_lock_unavailable(mock_connection):

    mock_engine, connection = mock_connection

    connection.execute.return_value.scalar_one.return_value = (
        False
    )

    with locking.booking_lock(BOOKING_ID) as acquired:

        assert acquired is False


# Test 6: Transaction ends after successful operation
def test_transaction_cleanup(mock_connection):

    mock_engine, connection = mock_connection

    connection.execute.return_value.scalar_one.return_value = (
        True
    )

    transaction = mock_engine.begin.return_value

    with locking.booking_lock(BOOKING_ID):

        transaction.__exit__.assert_not_called()

    transaction.__exit__.assert_called_once_with(
        None,
        None,
        None,
    )


# Test 7: Transaction exits after operation failure
def test_transaction_cleanup_after_failure(mock_connection):

    mock_engine, connection = mock_connection

    connection.execute.return_value.scalar_one.return_value = (
        True
    )

    transaction = mock_engine.begin.return_value

    with pytest.raises(RuntimeError):

        with locking.booking_lock(BOOKING_ID):

            raise RuntimeError("Booking operation failed")

    transaction.__exit__.assert_called_once()

    exception_type = (
        transaction.__exit__.call_args.args[0]
    )

    assert exception_type is RuntimeError


# Test 8: Database failure during lock acquisition
def test_lock_database_failure(mock_connection):

    mock_engine, connection = mock_connection

    connection.execute.side_effect = RuntimeError(
        "Database unavailable"
    )

    with pytest.raises(RuntimeError):

        with locking.booking_lock(BOOKING_ID):

            pytest.fail("Lock should not be acquired")

    transaction = mock_engine.begin.return_value

    transaction.__exit__.assert_called_once()
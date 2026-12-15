from unittest.mock import MagicMock
from uuid import UUID

import pytest

from events_service import repository


BOOKING_ID = UUID(
    "550e8400-e29b-41d4-a716-446655440000"
)

EVENT_ID = 1


@pytest.fixture
def db():
    return MagicMock()


# Simulate a database query result
def query_result(row):
    result = MagicMock()

    result.mappings.return_value.first.return_value = row
    result.mappings.return_value.one.return_value = row
    result.first.return_value = row

    return result


def event_data(available_seats):
    return {
        "id": EVENT_ID,
        "capacity": 10,
        "available_seats": available_seats,
    }


def reservation_data(status):
    return {
        "booking_id": BOOKING_ID,
        "event_id": EVENT_ID,
        "status": status,
    }


# Test 1: Successfully reserve an available seat
def test_successful_reservation(db):

    db.execute.side_effect = [
        query_result(event_data(10)),
        query_result(None),
        query_result((BOOKING_ID,)),
        query_result({"available_seats": 9}),
    ]

    result = repository.reserve_seat(
        db, EVENT_ID, BOOKING_ID
    )

    assert result["status"] == "reserved"
    assert result["available_seats"] == 9
    assert db.execute.call_count == 4

    insert_parameters = (
        db.execute.call_args_list[2].args[1]
    )

    assert insert_parameters["status"] == "reserved"


# Test 2: Persist a rejected reservation
def test_rejected_reservation(db):

    db.execute.side_effect = [
        query_result(event_data(0)),
        query_result(None),
        query_result((BOOKING_ID,)),
    ]

    with pytest.raises(
        repository.EventConflictError,
        match="No available seats",
    ):
        repository.reserve_seat(
            db, EVENT_ID, BOOKING_ID
        )

    assert db.execute.call_count == 3

    insert_parameters = (
        db.execute.call_args_list[2].args[1]
    )

    assert insert_parameters["status"] == "rejected"

    # Transaction must exit successfully before
    # returning the conflict to the caller
    db.begin.return_value.__exit__.assert_called_once_with(
        None, None, None
    )


# Test 3: Reject a delayed request even when
# new seats become available
def test_delayed_rejected_request(db):

    db.execute.side_effect = [
        query_result(event_data(5)),
        query_result(reservation_data("rejected")),
    ]

    with pytest.raises(
        repository.EventConflictError,
        match="No available seats",
    ):
        repository.reserve_seat(
            db, EVENT_ID, BOOKING_ID
        )

    # No new reservation or seat deduction
    assert db.execute.call_count == 2


# Test 4: A rejected reservation cannot release a seat
def test_release_rejected_reservation(db):

    db.execute.side_effect = [
        query_result(event_data(5)),
        query_result(reservation_data("rejected")),
    ]

    with pytest.raises(
        repository.EventConflictError,
        match="Rejected reservation cannot be released",
    ):
        repository.release_seat(
            db, EVENT_ID, BOOKING_ID
        )

    # No seat update
    assert db.execute.call_count == 2


# Test 5: Duplicate reservation does not deduct seats
def test_duplicate_reservation(db):

    db.execute.side_effect = [
        query_result(event_data(9)),
        query_result(reservation_data("reserved")),
    ]

    result = repository.reserve_seat(
        db, EVENT_ID, BOOKING_ID
    )

    assert result["status"] == "reserved"
    assert result["available_seats"] == 9

    assert db.execute.call_count == 2


# Test 6: A released reservation cannot be reserved again
def test_reserve_released_booking(db):

    db.execute.side_effect = [
        query_result(event_data(10)),
        query_result(reservation_data("released")),
    ]

    with pytest.raises(
        repository.EventConflictError,
        match="Reservation has already been released",
    ):
        repository.reserve_seat(
            db, EVENT_ID, BOOKING_ID
        )

    assert db.execute.call_count == 2


# Test 7: Duplicate release does not increase seats
def test_duplicate_release(db):

    db.execute.side_effect = [
        query_result(event_data(10)),
        query_result(reservation_data("released")),
    ]

    result = repository.release_seat(
        db, EVENT_ID, BOOKING_ID
    )

    assert result["status"] == "released"
    assert result["available_seats"] == 10

    assert db.execute.call_count == 2
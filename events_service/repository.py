from sqlalchemy import text
from sqlalchemy.orm import Session

from events_service.schemas import EventCreate, EventUpdate


class EventNotFoundError(Exception):
    pass


class EventConflictError(Exception):
    pass


# Create a new event
def create_event(db: Session, event: EventCreate):
    query = text("""
        INSERT INTO events (
            name,
            location,
            date,
            capacity,
            available_seats
        )
        VALUES (
            :name,
            :location,
            :date,
            :capacity,
            :capacity
        )
        RETURNING *
    """)

    with db.begin():
        result = db.execute(
            query, event.model_dump()
        ).mappings().one()

        return dict(result)


# Get all events
def get_all_events(db: Session):
    query = text("""
        SELECT *
        FROM events
        ORDER BY id
    """)

    result = db.execute(query).mappings().all()

    return [dict(row) for row in result]


# Get one event by ID
def get_event(db: Session, event_id: int):
    query = text("""
        SELECT *
        FROM events
        WHERE id = :event_id
    """)

    result = db.execute(
        query, {"event_id": event_id}
    ).mappings().first()

    if result is None:
        raise EventNotFoundError("Event not found")

    return dict(result)


# Update an existing event
def update_event(
    db: Session,
    event_id: int,
    event: EventUpdate
):
    with db.begin():
        current = db.execute(
            text("""
                SELECT *
                FROM events
                WHERE id = :event_id
                FOR UPDATE
            """),
            {"event_id": event_id}
        ).mappings().first()

        if current is None:
            raise EventNotFoundError("Event not found")

        reserved_seats = (
            current["capacity"]
            - current["available_seats"]
        )

        if event.capacity < reserved_seats:
            raise EventConflictError(
                "Capacity cannot be lower than reserved seats"
            )

        parameters = event.model_dump()
        parameters["event_id"] = event_id
        parameters["available_seats"] = (
            event.capacity - reserved_seats
        )

        result = db.execute(
            text("""
                UPDATE events
                SET name = :name,
                    location = :location,
                    date = :date,
                    capacity = :capacity,
                    available_seats = :available_seats
                WHERE id = :event_id
                RETURNING *
            """),
            parameters
        ).mappings().one()

        return dict(result)


# Delete an event without reservation history
def delete_event(db: Session, event_id: int):
    with db.begin():
        current = db.execute(
            text("""
                SELECT id
                FROM events
                WHERE id = :event_id
                FOR UPDATE
            """),
            {"event_id": event_id}
        ).first()

        if current is None:
            raise EventNotFoundError("Event not found")

        reservation = db.execute(
            text("""
                SELECT booking_id
                FROM seat_reservations
                WHERE event_id = :event_id
                LIMIT 1
            """),
            {"event_id": event_id}
        ).first()

        if reservation is not None:
            raise EventConflictError(
                "Cannot delete an event with reservation history"
            )

        db.execute(
            text("""
                DELETE FROM events
                WHERE id = :event_id
            """),
            {"event_id": event_id}
        )
 
# Reserve one seat atomically
def reserve_seat(db: Session, event_id: int, booking_id):

    rejected = False
    response = None

    with db.begin():

        # Lock the event row
        event = db.execute(
            text("""
                SELECT *
                FROM events
                WHERE id = :event_id
                FOR UPDATE
            """),
            {"event_id": event_id}
        ).mappings().first()

        if event is None:
            raise EventNotFoundError("Event not found")

        parameters = {
            "event_id": event_id,
            "booking_id": booking_id,
        }

        # Check for an existing reservation
        existing = db.execute(
            text("""
                SELECT *
                FROM seat_reservations
                WHERE booking_id = :booking_id
            """),
            parameters
        ).mappings().first()

        if existing is not None:

            if existing["event_id"] != event_id:
                raise EventConflictError(
                    "Booking ID belongs to another event"
                )

            if existing["status"] == "released":
                raise EventConflictError(
                    "Reservation has already been released"
                )

            if existing["status"] == "rejected":
                raise EventConflictError(
                    "No available seats"
                )

            return {
                "event_id": event_id,
                "booking_id": booking_id,
                "status": "reserved",
                "available_seats": event["available_seats"],
            }

        # Determine the reservation outcome
        rejected = event["available_seats"] <= 0

        parameters["status"] = (
            "rejected" if rejected else "reserved"
        )

        # Persist the reservation decision
        reservation = db.execute(
            text("""
                INSERT INTO seat_reservations (
                    booking_id,
                    event_id,
                    status
                )
                VALUES (
                    :booking_id,
                    :event_id,
                    :status
                )
                ON CONFLICT (booking_id) DO NOTHING
                RETURNING booking_id
            """),
            parameters
        ).first()

        if reservation is None:
            raise EventConflictError(
                "Booking ID already exists"
            )

        # Decrease seats only for successful reservations
        if not rejected:

            result = db.execute(
                text("""
                    UPDATE events
                    SET available_seats = available_seats - 1
                    WHERE id = :event_id
                    RETURNING available_seats
                """),
                {"event_id": event_id}
            ).mappings().one()

            response = {
                "event_id": event_id,
                "booking_id": booking_id,
                "status": "reserved",
                "available_seats": result["available_seats"],
            }

    # Raise the conflict only after committing the rejection
    if rejected:
        raise EventConflictError("No available seats")

    return response

        
# Release one reserved seat atomically
def release_seat(db: Session, event_id: int, booking_id):
    with db.begin():

        # Lock the event row
        event = db.execute(
            text("""
                SELECT *
                FROM events
                WHERE id = :event_id
                FOR UPDATE
            """),
            {"event_id": event_id}
        ).mappings().first()

        if event is None:
            raise EventNotFoundError("Event not found")

        parameters = {
            "event_id": event_id,
            "booking_id": booking_id
        }

        # Find the reservation
        reservation = db.execute(
            text("""
                SELECT *
                FROM seat_reservations
                WHERE booking_id = :booking_id
            """),
            parameters
        ).mappings().first()

        if reservation is None:
            raise EventNotFoundError("Reservation not found")

        if reservation["event_id"] != event_id:
            raise EventConflictError(
                "Booking ID belongs to another event"
            )
            
        # Rejected reservations cannot release seats
        if reservation["status"] == "rejected":
            raise EventConflictError(
                "Rejected reservation cannot be released"
            )

        # Return safely if already released
        if reservation["status"] == "released":
            return {
                "event_id": event_id,
                "booking_id": booking_id,
                "status": "released",
                "available_seats": event["available_seats"]
            }

        # Mark the reservation as released
        db.execute(
            text("""
                UPDATE seat_reservations
                SET status = 'released',
                    updated_at = NOW()
                WHERE booking_id = :booking_id
            """),
            parameters
        )

        # Increase available seats
        result = db.execute(
            text("""
                UPDATE events
                SET available_seats = available_seats + 1
                WHERE id = :event_id
                RETURNING available_seats
            """),
            parameters
        ).mappings().one()

        return {
            "event_id": event_id,
            "booking_id": booking_id,
            "status": "released",
            "available_seats": result["available_seats"]
        }
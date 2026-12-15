# Event Ticket Booking System - Data Models

## 1. General Rules

- All API requests and responses use JSON.
- Pydantic is used for data validation.
- PostgreSQL is used for persistent storage.
- All timestamps use UTC and ISO 8601 format.
- Each booking reserves exactly one seat.
- All user data is synthetic.

## 2. Events Service

### Event Model

| Field | Type | Constraints |
|-------|------|-------------|
| id | Integer | Primary key, auto-generated |
| name | String | Required, 3-200 characters |
| location | String | Required, 2-200 characters |
| date | DateTime | Required |
| capacity | Integer | Greater than zero |
| available_seats | Integer | Between 0 and capacity |

### Event Create Request

{
    "name": "Technology Conference",
    "location": "Conference Hall",
    "date": "2027-01-20T10:00:00Z",
    "capacity": 50
}

### Event Response

{
    "id": 1,
    "name": "Technology Conference",
    "location": "Conference Hall",
    "date": "2027-01-20T10:00:00Z",
    "capacity": 50,
    "available_seats": 50
}

### Seat Reservation Model

| Field | Type | Constraints |
|-------|------|-------------|
| booking_id | UUID | Primary key |
| event_id | Integer | Foreign key to events |
| status | String | reserved, released or rejected |
| created_at | DateTime | Auto-generated |
| updated_at | DateTime | Updated on state change |

### Reserve Seat Request

{
    "booking_id": "550e8400-e29b-41d4-a716-446655440000",
    "quantity": 1
}

### Reserve Seat Response

{
    "event_id": 1,
    "booking_id": "550e8400-e29b-41d4-a716-446655440000",
    "status": "reserved",
    "available_seats": 49
}

### Release Seat Request

{
    "booking_id": "550e8400-e29b-41d4-a716-446655440000",
    "quantity": 1
}

### Release Seat Response

{
    "event_id": 1,
    "booking_id": "550e8400-e29b-41d4-a716-446655440000",
    "status": "released",
    "available_seats": 50
}

### Event Constraints

- Available seats cannot be negative.
- Available seats cannot exceed capacity.
- Reservation and release operations must be atomic.
- Each booking ID identifies only one reservation.
- A released reservation cannot be reserved again.
- Event capacity cannot be reduced below reserved seats.
- Events with reservation history cannot be deleted.
- Rejected reservation decisions are stored permanently
  for the same booking ID.
- A rejected reservation cannot deduct or release seats.
- Delayed requests must respect the stored reservation
  decision.
  
## 3. Booking Service

### Booking Model

| Field | Type | Constraints |
|-------|------|-------------|
| id | UUID | Primary key |
| event_id | Integer | Required, positive |
| user_id | Integer | Required, positive |
| status | String | Valid booking status |
| idempotency_key | String | Required, unique |
| created_at | DateTime | Auto-generated |
| updated_at | DateTime | Updated on state change |

### Booking Status

- pending: Reservation is being processed or reconciled.
- confirmed: Seat reservation completed successfully.
- cancelling: Seat release is being processed.
- cancelled: Booking was cancelled successfully.
- failed: Booking was definitively rejected.

### Create Booking Request

Required HTTP header:

Idempotency-Key: booking-request-001

Request body:

{
    "event_id": 1,
    "user_id": 101
}

### Booking Response

{
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "event_id": 1,
    "user_id": 101,
    "status": "confirmed",
    "created_at": "2026-12-13T18:00:00Z",
    "updated_at": "2026-12-13T18:00:01Z"
}

### Booking Constraints

- Each booking reserves one seat.
- Booking IDs must remain unchanged during retries.
- Idempotency keys must be unique.
- The original request payload must be checked
  when an idempotency key is reused.
- Confirm a booking only after successful reservation.
- Cancel a booking only after successful seat release.
- Uncertain reservation results must remain pending
  until reconciliation.
- Uncertain cancellation results must remain cancelling
  until reconciliation.

## 4. Transactional Outbox Model

| Field | Type | Constraints |
|-------|------|-------------|
| event_message_id | UUID | Primary key |
| booking_id | UUID | Foreign key to bookings |
| event_type | String | booking.confirmed |
| payload | JSON | Required |
| published | Boolean | Default false |
| attempts | Integer | Default 0 |
| created_at | DateTime | Auto-generated |
| published_at | DateTime | Nullable |

### Outbox Constraints

- Booking confirmation and outbox creation must occur
  in the same database transaction.
- Unpublished events must be retried.
- Retries must preserve the original event message ID.
- Events are marked as published after successful
  publication to Redis Streams.

## 5. Notification Service

### Notification Model

| Field | Type | Constraints |
|-------|------|-------------|
| id | UUID | Primary key |
| event_message_id | UUID | Unique |
| booking_id | UUID | Required |
| event_id | Integer | Required |
| user_id | Integer | Required |
| message | String | Required |
| created_at | DateTime | Auto-generated |

### Notification Response

{
    "id": "660e8400-e29b-41d4-a716-446655440001",
    "event_message_id": "52f25036-e990-4dcf-97c0-d20eab272019",
    "booking_id": "550e8400-e29b-41d4-a716-446655440000",
    "event_id": 1,
    "user_id": 101,
    "message": "Your ticket booking has been confirmed.",
    "created_at": "2026-12-13T18:00:02Z"
}

### Notification Constraints

- Each event message ID must be unique.
- Duplicate events must not create duplicate notifications.
- Messages must be acknowledged after database storage.
- Notifications must not modify event or booking data.

## 6. Database Ownership

| Table | Owner |
|-------|-------|
| events | Events Service |
| seat_reservations | Events Service |
| bookings | Booking Service |
| outbox_events | Booking Service |
| notifications | Notification Service |

- All services use one PostgreSQL instance.
- Each service manages its own tables.
- Services must not directly modify tables owned
  by other services.
- Cross-service references are managed through
  API contracts rather than database foreign keys.

## 7. Consistency Rules

- Strong consistency for seat inventory.
- Eventual consistency for notifications.
- Atomic transactions for seat reservation and release.
- Idempotent operations for safe retries.
- Persistent storage for all application state.

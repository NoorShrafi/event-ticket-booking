# Event Ticket Booking System - API Contracts

## 1. General Information

- Architecture: Microservices
- Framework: FastAPI
- Communication: REST API and Redis Streams
- Data Format: JSON
- Database: PostgreSQL
- Tickets per booking: 1
- Seat management: Unnumbered seats

## 2. Service Ports

| Service | Port |
|---------|------|
| Events Service | 8001 |
| Booking Service | 8002 |
| Notification Service | 8003 |
| PostgreSQL | 5432 |
| Redis | 6379 |

## 3. Events Service

Responsible for managing events, available seats,
and atomic seat reservations.

| Method | Endpoint | Description | Success Code |
|--------|----------|-------------|--------------|
| POST | /events | Create an event | 201 |
| GET | /events | List all events | 200 |
| GET | /events/{id} | Get event details | 200 |
| PUT | /events/{id} | Update an event | 200 |
| DELETE | /events/{id} | Delete an event without bookings | 204 |
| POST | /events/{id}/reserve | Reserve one seat | 200 |
| POST | /events/{id}/release | Release a reserved seat | 200 |
| GET | /health | Check service health | 200 |

### Seat Reservation Rules

- Seat reservation must be atomic.
- Available seats must never become negative.
- Repeated reservation requests with the same booking ID
  must not reserve additional seats.
- Repeated release requests must not increase capacity.
- Return 409 if no seats are available.
- Return 404 if the event does not exist.
- Event updates must respect existing reservations.

## 4. Booking Service

Responsible for managing bookings, coordinating reservations,
handling failures, and publishing booking events.

| Method | Endpoint | Description | Success Code |
|--------|----------|-------------|--------------|
| POST | /bookings | Create a booking | 201 |
| GET | /bookings | List all bookings | 200 |
| GET | /bookings/{id} | Get booking details | 200 |
| DELETE | /bookings/{id} | Cancel a booking | 204 |
| GET | /health | Check service health | 200 |

### Booking Rules

- Each booking reserves one seat.
- POST /bookings requires an Idempotency-Key header.
- Repeated requests with the same key and payload
  must return the original result.
- Reusing a key with a different payload returns 409.
- Booking IDs use UUID.
- A booking is confirmed only after seat reservation succeeds.
- An uncertain reservation result must be reconciled.
- Cancellation must safely release the reserved seat.
- Confirmed booking events must be stored in an outbox
  before being published to Redis Streams.

## 5. Notification Service

Responsible for consuming booking events and storing
notifications asynchronously.

| Method | Endpoint | Description | Success Code |
|--------|----------|-------------|--------------|
| GET | /notifications | List all notifications | 200 |
| GET | /notifications/{id} | Get notification details | 200 |
| GET | /notifications/user/{user_id} | List user notifications | 200 |
| GET | /health | Check service health | 200 |

### Notification Rules

- Consume events from the booking_events Redis Stream.
- Each event must have a unique event_message_id.
- Duplicate events must not create duplicate notifications.
- Acknowledge messages only after successful storage.
- Recover unacknowledged messages after service failure.
- Notifications must not modify booking or event data.

## 6. HTTP Status Codes

| Code | Description |
|------|-------------|
| 200 | Successful request |
| 201 | Resource created |
| 204 | Successful operation without response body |
| 400 | Invalid request |
| 404 | Resource not found |
| 409 | Conflict or no available seats |
| 422 | Validation error |
| 500 | Internal server error |
| 503 | Required service unavailable |
| 504 | Upstream service timeout |

## 7. Fault Tolerance Configuration

- HTTP timeout: 2 seconds.
- Maximum retries: 2.
- Retry backoff: 0.5 seconds, then 1 second.
- Retry only temporary failures.
- Do not retry permanent client errors.
- Preserve booking IDs during retries.
- Store unpublished events using Transactional Outbox.

## 8. Consistency Model

- Strong consistency for seat reservations.
- Eventual consistency for notifications.
- PostgreSQL atomic transactions prevent overbooking.
- Redis Streams supports asynchronous event delivery.
- Idempotency protects against duplicate operations.

## 9. API Documentation

Each service provides Swagger documentation at /docs
and OpenAPI specifications at /openapi.json.

## 10. Project Scope

- No authentication or authorization implementation.
- No online payment.
- No graphical user interface.
- No external email or SMS services.
- Synthetic user data only.

## 11. Concurrency and Recovery

- PostgreSQL row-level locks protect seat inventory.
- PostgreSQL transaction-level advisory locks coordinate
  booking operations across service replicas.
- Booking state is rechecked after acquiring the lock.
- Concurrent processing of the same booking returns 503
  when the advisory lock is unavailable.
- Rejected reservation decisions are persisted to prevent
  delayed requests from reserving seats incorrectly.
- Events with any reservation history cannot be deleted.
- Invalid upstream responses return 502 Bad Gateway.
- The outbox publisher uses FOR UPDATE SKIP LOCKED.
- Booking recovery retries incomplete operations.
- Redis consumer groups distribute notification processing.
- XAUTOCLAIM recovers unacknowledged messages.
- A recovery cursor tracks the pending-message scan position.
- Invalid messages are stored in a dead letter stream.
- Notification deduplication uses unique event message IDs.
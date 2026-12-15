-- Event Ticket Booking System
-- PostgreSQL Database Schema

-- ==========================================
-- Events Service
-- ==========================================

CREATE TABLE IF NOT EXISTS events (
    id SERIAL PRIMARY KEY,
    name VARCHAR(200) NOT NULL,
    location VARCHAR(200) NOT NULL,
    date TIMESTAMPTZ NOT NULL,
    capacity INTEGER NOT NULL CHECK (capacity > 0),
    available_seats INTEGER NOT NULL,

    CONSTRAINT valid_available_seats
        CHECK (
            available_seats >= 0
            AND available_seats <= capacity
        )
);

CREATE TABLE IF NOT EXISTS seat_reservations (
    booking_id UUID PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id),
    status VARCHAR(20) NOT NULL
        CHECK (status IN ('reserved', 'released', 'rejected')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ==========================================
-- Booking Service
-- ==========================================

CREATE TABLE IF NOT EXISTS bookings (
    id UUID PRIMARY KEY,
    event_id INTEGER NOT NULL CHECK (event_id > 0),
    user_id INTEGER NOT NULL CHECK (user_id > 0),
    status VARCHAR(20) NOT NULL DEFAULT 'pending'
        CHECK (
            status IN (
                'pending',
                'confirmed',
                'cancelling',
                'cancelled',
                'failed'
            )
        ),
    idempotency_key VARCHAR(255) NOT NULL UNIQUE,
    failure_code INTEGER,
    failure_detail TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS outbox_events (
    event_message_id UUID PRIMARY KEY,
    booking_id UUID NOT NULL REFERENCES bookings(id),
    event_type VARCHAR(50) NOT NULL
        CHECK (event_type = 'booking.confirmed'),
    payload JSONB NOT NULL,
    published BOOLEAN NOT NULL DEFAULT FALSE,
    attempts INTEGER NOT NULL DEFAULT 0
        CHECK (attempts >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    published_at TIMESTAMPTZ,

    UNIQUE (booking_id, event_type)
);

-- ==========================================
-- Notification Service
-- ==========================================

CREATE TABLE IF NOT EXISTS notifications (
    id UUID PRIMARY KEY,
    event_message_id UUID NOT NULL UNIQUE,
    booking_id UUID NOT NULL,
    event_id INTEGER NOT NULL CHECK (event_id > 0),
    user_id INTEGER NOT NULL CHECK (user_id > 0),
    message TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ==========================================
-- Database Indexes
-- ==========================================

CREATE INDEX IF NOT EXISTS idx_reservations_event
    ON seat_reservations(event_id);

CREATE INDEX IF NOT EXISTS idx_bookings_event
    ON bookings(event_id);

CREATE INDEX IF NOT EXISTS idx_bookings_user
    ON bookings(user_id);

CREATE INDEX IF NOT EXISTS idx_bookings_status
    ON bookings(status);

CREATE INDEX IF NOT EXISTS idx_outbox_unpublished
    ON outbox_events(created_at)
    WHERE published = FALSE;

CREATE INDEX IF NOT EXISTS idx_notifications_user
    ON notifications(user_id);
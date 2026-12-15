from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, AwareDatetime


# Booking lifecycle states
BookingStatus = Literal[
    "pending",
    "confirmed",
    "cancelling",
    "cancelled",
    "failed",
]


# Request model for creating a booking
class BookingCreate(BaseModel):
    event_id: int = Field(gt=0)
    user_id: int = Field(gt=0)


# Response model for a booking
class BookingResponse(BookingCreate):
    id: UUID
    status: BookingStatus
    created_at: AwareDatetime
    updated_at: AwareDatetime


# Internal booking data model
class BookingRecord(BookingResponse):
    idempotency_key: str = Field(
        min_length=1,
        max_length=255,
    )
    failure_code: int | None = None
    failure_detail: str | None = None


# Event published after successful booking
class BookingConfirmedEvent(BaseModel):
    event_message_id: UUID
    event_type: Literal["booking.confirmed"] = "booking.confirmed"
    booking_id: UUID
    event_id: int = Field(gt=0)
    user_id: int = Field(gt=0)
    created_at: AwareDatetime


# Health check response
class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str = "booking-service"
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    Field,
    AwareDatetime,
    ConfigDict,
)


# Booking event received from Redis Streams
class BookingConfirmedEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_message_id: UUID
    event_type: Literal["booking.confirmed"]
    booking_id: UUID
    event_id: int = Field(gt=0)
    user_id: int = Field(gt=0)
    created_at: AwareDatetime


# Internal model for creating a notification
class NotificationCreate(BaseModel):
    event_message_id: UUID
    booking_id: UUID
    event_id: int = Field(gt=0)
    user_id: int = Field(gt=0)
    message: str = Field(min_length=1)


# Response model for a notification
class NotificationResponse(NotificationCreate):
    id: UUID
    created_at: AwareDatetime


# Health check response
class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str = "notification-service"
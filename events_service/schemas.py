from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, AwareDatetime


# Request model for creating an event
class EventCreate(BaseModel):
    name: str = Field(min_length=3, max_length=200)
    location: str = Field(min_length=2, max_length=200)
    date: AwareDatetime
    capacity: int = Field(gt=0)


# Request model for updating an event
class EventUpdate(EventCreate):
    pass


# Response model for an event
class EventResponse(EventCreate):
    id: int
    available_seats: int = Field(ge=0)


# Request model for reserving or releasing a seat
class SeatRequest(BaseModel):
    booking_id: UUID
    quantity: Literal[1] = 1


# Response model for seat operations
class SeatResponse(BaseModel):
    event_id: int
    booking_id: UUID
    status: Literal["reserved", "released"]
    available_seats: int = Field(ge=0)


# Internal reservation data model
class SeatReservation(BaseModel):
    booking_id: UUID
    event_id: int
    status: Literal["reserved", "released", "rejected"]
    created_at: datetime
    updated_at: datetime


# Health check response
class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str = "events-service"
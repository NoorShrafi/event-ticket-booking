import asyncio
import os

from fastapi import Request
from fastapi import FastAPI, Depends, HTTPException, Response
from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError

from database.connection import get_db
from events_service import repository
from events_service.schemas import (
    EventCreate,
    EventUpdate,
    EventResponse,
    SeatRequest,
    SeatResponse,
    HealthResponse,
)

app = FastAPI(
    title="Events Service",
    description="Manages events and atomic seat reservations.",
    version="1.0.0",
)

# Artificial delay for performance and fault testing
EVENTS_DELAY_SECONDS = float(
    os.getenv("EVENTS_DELAY_SECONDS", "0")
)


@app.middleware("http")
async def simulate_latency(
    request: Request,
    call_next,
):

    if (
        EVENTS_DELAY_SECONDS > 0
        and request.method == "POST"
        and request.url.path.endswith("/reserve")
    ):

        await asyncio.sleep(
            EVENTS_DELAY_SECONDS
        )

    return await call_next(request)

# Handle database connection failures
@app.exception_handler(OperationalError)
async def database_error_handler(request, exc):
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=503,
        content={"detail": "Database unavailable"},
    )


# Health check
@app.get("/health", response_model=HealthResponse)
def health_check():
    return HealthResponse()


# Create an event
@app.post(
    "/events",
    response_model=EventResponse,
    status_code=201,
)
def create_event(
    event: EventCreate,
    db: Session = Depends(get_db),
):
    return repository.create_event(db, event)


# List all events
@app.get("/events", response_model=list[EventResponse])
def get_all_events(db: Session = Depends(get_db)):
    return repository.get_all_events(db)


# Get event details
@app.get("/events/{event_id}", response_model=EventResponse)
def get_event(
    event_id: int,
    db: Session = Depends(get_db),
):
    try:
        return repository.get_event(db, event_id)

    except repository.EventNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        )


# Update an event
@app.put("/events/{event_id}", response_model=EventResponse)
def update_event(
    event_id: int,
    event: EventUpdate,
    db: Session = Depends(get_db),
):
    try:
        return repository.update_event(db, event_id, event)

    except repository.EventNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        )

    except repository.EventConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        )


# Delete an event
@app.delete("/events/{event_id}", status_code=204)
def delete_event(
    event_id: int,
    db: Session = Depends(get_db),
):
    try:
        repository.delete_event(db, event_id)
        return Response(status_code=204)

    except repository.EventNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        )

    except repository.EventConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        )


# Reserve one seat
@app.post(
    "/events/{event_id}/reserve",
    response_model=SeatResponse,
)
def reserve_seat(
    event_id: int,
    request: SeatRequest,
    db: Session = Depends(get_db),
):
    try:
        return repository.reserve_seat(
            db,
            event_id,
            request.booking_id,
        )

    except repository.EventNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        )

    except repository.EventConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        )


# Release one reserved seat
@app.post(
    "/events/{event_id}/release",
    response_model=SeatResponse,
)
def release_seat(
    event_id: int,
    request: SeatRequest,
    db: Session = Depends(get_db),
):
    try:
        return repository.release_seat(
            db,
            event_id,
            request.booking_id,
        )

    except repository.EventNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        )

    except repository.EventConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        )
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from uuid import UUID

from dotenv import load_dotenv
from fastapi import (
    FastAPI,
    Depends,
    Header,
    HTTPException,
    Response,
)
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from database.connection import get_db
from booking_service import repository
from booking_service import service
from booking_service import outbox
from booking_service import recovery
from booking_service.schemas import (
    BookingCreate,
    BookingResponse,
    HealthResponse,
)


load_dotenv()

logger = logging.getLogger(__name__)

BACKGROUND_TASKS_ENABLED = (
    os.getenv(
        "BACKGROUND_TASKS_ENABLED", "true"
    ).lower() == "true"
)

OUTBOX_INTERVAL = 3
RECOVERY_INTERVAL = 10


# Execute a periodic background task
async def periodic_task(operation, interval, stop_event):

    while not stop_event.is_set():

        try:
            await asyncio.to_thread(operation)

        except Exception:
            logger.exception(
                "Background operation failed: %s",
                operation.__name__,
            )

        try:
            await asyncio.wait_for(
                stop_event.wait(),
                timeout=interval,
            )

        except asyncio.TimeoutError:
            pass


# Manage application startup and shutdown
@asynccontextmanager
async def lifespan(app: FastAPI):

    stop_event = asyncio.Event()
    tasks = []

    if BACKGROUND_TASKS_ENABLED:

        tasks.append(
            asyncio.create_task(
                periodic_task(
                    outbox.publish_pending_events,
                    OUTBOX_INTERVAL,
                    stop_event,
                )
            )
        )

        tasks.append(
            asyncio.create_task(
                periodic_task(
                    recovery.recover_pending_operations,
                    RECOVERY_INTERVAL,
                    stop_event,
                )
            )
        )

    try:
        yield

    finally:
        stop_event.set()

        if tasks:
            await asyncio.gather(
                *tasks,
                return_exceptions=True,
            )


app = FastAPI(
    title="Booking Service",
    description=(
        "Manages bookings, idempotency, "
        "fault recovery and booking events."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


# Handle database connection failures
@app.exception_handler(OperationalError)
async def database_error_handler(request, exc):

    return JSONResponse(
        status_code=503,
        content={"detail": "Database unavailable"},
    )


# Health check
@app.get("/health", response_model=HealthResponse)
def health_check():
    return HealthResponse()


# Create a booking
@app.post(
    "/bookings",
    response_model=BookingResponse,
    status_code=201,
)
def create_booking(
    request: BookingCreate,
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
    ),
    db: Session = Depends(get_db),
):

    try:
        return service.create_booking(
            db,
            request,
            idempotency_key,
        )

    except repository.BookingConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        )

    except service.BookingServiceError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
        )


# List all bookings
@app.get(
    "/bookings",
    response_model=list[BookingResponse],
)
def get_all_bookings(
    db: Session = Depends(get_db),
):

    return repository.get_all_bookings(db)


# Get booking details
@app.get(
    "/bookings/{booking_id}",
    response_model=BookingResponse,
)
def get_booking(
    booking_id: UUID,
    db: Session = Depends(get_db),
):

    try:
        return repository.get_booking(
            db,
            booking_id,
        )

    except repository.BookingNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        )


# Cancel a booking
@app.delete(
    "/bookings/{booking_id}",
    status_code=204,
)
def cancel_booking(
    booking_id: UUID,
    db: Session = Depends(get_db),
):

    try:
        service.cancel_booking(
            db,
            booking_id,
        )

        return Response(status_code=204)

    except repository.BookingNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        )

    except repository.BookingConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        )

    except service.BookingServiceError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
        )
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from uuid import UUID

from dotenv import load_dotenv
from fastapi import (
    FastAPI,
    Depends,
    HTTPException,
    Path,
)
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from database.connection import get_db
from notification_service import repository
from notification_service import consumer
from notification_service.schemas import (
    NotificationResponse,
    HealthResponse,
)


load_dotenv()

logger = logging.getLogger(__name__)

BACKGROUND_TASKS_ENABLED = (
    os.getenv(
        "BACKGROUND_TASKS_ENABLED", "true"
    ).lower() == "true"
)

CONSUMER_INTERVAL = 1
RECOVERY_INTERVAL = 10


# Execute periodic background operations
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
                    consumer.consume_new_messages,
                    CONSUMER_INTERVAL,
                    stop_event,
                )
            )
        )

        tasks.append(
            asyncio.create_task(
                periodic_task(
                    consumer.recover_pending_messages,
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
    title="Notification Service",
    description=(
        "Receives booking events asynchronously "
        "and manages persistent notifications."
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
@app.get(
    "/health",
    response_model=HealthResponse,
)
def health_check():

    return HealthResponse()


# List all notifications
@app.get(
    "/notifications",
    response_model=list[NotificationResponse],
)
def get_all_notifications(
    db: Session = Depends(get_db),
):

    return repository.get_all_notifications(db)


# Get notifications belonging to a user
@app.get(
    "/notifications/user/{user_id}",
    response_model=list[NotificationResponse],
)
def get_user_notifications(
    user_id: int = Path(gt=0),
    db: Session = Depends(get_db),
):

    return repository.get_user_notifications(
        db,
        user_id,
    )


# Get a notification by ID
@app.get(
    "/notifications/{notification_id}",
    response_model=NotificationResponse,
)
def get_notification(
    notification_id: UUID,
    db: Session = Depends(get_db),
):

    try:

        return repository.get_notification(
            db,
            notification_id,
        )

    except repository.NotificationNotFoundError as exc:

        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc